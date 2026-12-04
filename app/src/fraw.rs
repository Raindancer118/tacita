//! Fehlerberichte an den Fehlerdienst fraw (POST <adresse>/api/reports/new). Die Engine liefert einen bereinigten
//! Bericht ohne Patientendaten (fehlerbericht.py), hier kommen App, Version, System und Vorfalls-ID dazu. Was nicht
//! zugestellt werden kann, wartet in einer Warteschlange auf der Platte; die App zeigt solange den festen Code
//! OFFLINE_CODE. Der Schlüssel kommt nur im Release-Build hinein (GitHub-Secret), das Repo ist öffentlich.

use std::path::{Path, PathBuf};
use std::time::Duration;

use serde::{Deserialize, Serialize};

pub const OFFLINE_CODE: &str = "Q9Z2-NTZ";
pub const KEY: Option<&str> = option_env!("TACITA_FRAW_KEY");
const MAX_QUEUE: usize = 200;
const MAX_AGE_SECS: u64 = 30 * 24 * 3600;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Report {
    pub app: String,
    pub version: String,
    pub component: String,
    pub fingerprint: String,
    pub kind: String,
    pub severity: String,
    pub message: String,
    pub trace: Vec<String>,
    pub stage: String,
    pub occurred_at: String,
    pub report_id: String,
    pub os: String,
    pub arch: String,
    #[serde(default)]
    pub context: serde_json::Map<String, serde_json::Value>,
    /// Nur lokal, für das Alter in der Warteschlange
    #[serde(default, skip_serializing)]
    pub created: u64,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Outcome {
    Sending,
    Reported { code: String, incident: String },
    /// Nicht zugestellt (kein Netz, Server weg) oder vom Server abgelehnt
    NotReported,
}

impl Outcome {
    /// Zeile unter der Fehlermeldung, wie Uniqua sie zeigt
    pub fn line(&self) -> String {
        match self {
            Outcome::Sending => "Fehler wird gemeldet …".into(),
            Outcome::Reported { code, incident } => format!("Fehler {code} · Vorfall {incident}"),
            Outcome::NotReported => format!("Fehler {OFFLINE_CODE} · noch nicht gemeldet"),
        }
    }
}

/// Bericht aus dem Engine-Ereignis (Feld »bericht«). None, wenn die Engine keinen mitgeschickt hat.
pub fn report_from(bericht: &serde_json::Value, now: u64) -> Option<Report> {
    let s = |k: &str| bericht[k].as_str().unwrap_or("").to_string();
    let fingerprint = s("fingerprint");
    if fingerprint.is_empty() {
        return None;
    }
    let severity = match s("severity").as_str() {
        "" => "SCHWER".to_string(),
        other => other.to_string(),
    };
    Some(Report {
        app: "tacita".into(),
        version: env!("CARGO_PKG_VERSION").into(),
        component: s("component"),
        fingerprint,
        kind: s("kind"),
        severity,
        message: s("message"),
        trace: bericht["trace"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(String::from)).collect(),
        stage: s("stage"),
        occurred_at: iso_utc(now),
        report_id: uuid_v4(),
        os: std::env::consts::OS.into(),
        arch: std::env::consts::ARCH.into(),
        context: Default::default(),
        created: now,
    })
}

#[derive(Debug, PartialEq)]
pub enum Failure {
    /// Später noch einmal (kein Netz, 429, 5xx)
    Retry,
    /// Nie wieder versuchen (400, 401, 413): der Bericht selbst ist das Problem
    Drop,
}

/// Ein Bericht an fraw. Gleiche report_id liefert denselben Vorfall, Wiederholen ist deshalb sicher.
pub fn send(base: &str, key: &str, report: &Report) -> Result<(String, String), Failure> {
    let agent = ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(5))
        .timeout(Duration::from_secs(10)).build();
    let url = format!("{}/api/reports/new", base.trim_end_matches('/'));
    let resp = agent.post(&url).set("Authorization", &format!("Bearer {key}"))
        .set("User-Agent", &format!("tacita/{}", env!("CARGO_PKG_VERSION")))
        .send_json(report);
    match resp {
        Ok(r) if r.status() == 200 || r.status() == 201 => {
            let v: serde_json::Value = r.into_json().map_err(|_| Failure::Retry)?;
            match (v["code"].as_str(), v["incident"].as_str()) {
                (Some(c), Some(i)) => Ok((c.to_string(), i.to_string())),
                _ => Err(Failure::Retry),
            }
        }
        Ok(_) => Err(Failure::Retry),
        Err(ureq::Error::Status(400 | 401 | 413, _)) => Err(Failure::Drop),
        Err(_) => Err(Failure::Retry),
    }
}

pub fn queue_path() -> PathBuf {
    dirs::data_local_dir().unwrap_or_else(std::env::temp_dir).join("Tacita").join("fraw-warteschlange.json")
}

pub fn load(path: &Path) -> Vec<Report> {
    std::fs::read_to_string(path).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default()
}

pub fn save(path: &Path, queue: &[Report]) {
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let tmp = path.with_extension("tmp");
    if std::fs::write(&tmp, serde_json::to_string(queue).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(tmp, path);
    }
}

/// Bericht anhängen; die Warteschlange bleibt bei höchstens MAX_QUEUE Einträgen und 30 Tagen.
pub fn enqueue(path: &Path, report: Report, now: u64) {
    let mut q = load(path);
    q.retain(|r| now.saturating_sub(r.created) < MAX_AGE_SECS);
    q.push(report);
    let over = q.len().saturating_sub(MAX_QUEUE);
    q.drain(..over);
    save(path, &q);
}

/// Alles Wartende zustellen. Zugestelltes und Verworfenes fliegt raus, der Rest bleibt für später.
pub fn deliver(path: &Path, base: &str, key: &str) -> Vec<(String, Outcome)> {
    let mut out = vec![];
    let mut keep = vec![];
    for r in load(path) {
        match send(base, key, &r) {
            Ok((code, incident)) => out.push((r.report_id.clone(), Outcome::Reported { code, incident })),
            Err(Failure::Drop) => out.push((r.report_id.clone(), Outcome::NotReported)),
            Err(Failure::Retry) => {
                out.push((r.report_id.clone(), Outcome::NotReported));
                keep.push(r);
            }
        }
    }
    save(path, &keep);
    out
}

fn uuid_v4() -> String {
    use std::collections::hash_map::RandomState;
    use std::hash::{BuildHasher, Hasher};
    let mut bytes = [0u8; 16];
    for (i, chunk) in bytes.chunks_mut(8).enumerate() {
        let mut h = RandomState::new().build_hasher();
        h.write_u128(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos());
        h.write_usize(i);
        chunk.copy_from_slice(&h.finish().to_le_bytes());
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    let hex: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    format!("{}-{}-{}-{}-{}", &hex[0..8], &hex[8..12], &hex[12..16], &hex[16..20], &hex[20..32])
}

/// Unix-Sekunden als RFC 3339 in UTC, ohne eigene Zeitbibliothek (Algorithmus nach Howard Hinnant).
pub fn iso_utc(secs: u64) -> String {
    let days = (secs / 86400) as i64;
    let rem = secs % 86400;
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z.rem_euclid(146097);
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader, Read, Write};
    use std::net::TcpListener;

    fn bericht() -> serde_json::Value {
        serde_json::json!({"component": "engine", "stage": "lesen", "kind": "UnreadablePage",
                           "fingerprint": "engine.lesen.UnreadablePage", "severity": "WARNUNG",
                           "message": "Seite 3: ein Bild darin ist zu groß zum Lesen",
                           "trace": ["tacita/document.py:212 analyse"]})
    }

    /// Antwortet einmal mit `status` und `body`, gibt Kopfzeilen und Body der Anfrage zurück.
    fn server(status: &'static str, body: &'static str) -> (String, std::thread::JoinHandle<(String, String)>) {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", l.local_addr().unwrap());
        let h = std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut r = BufReader::new(s.try_clone().unwrap());
            let (mut head, mut len) = (String::new(), 0usize);
            loop {
                let mut line = String::new();
                r.read_line(&mut line).unwrap();
                if line.to_lowercase().starts_with("content-length:") {
                    len = line[15..].trim().parse().unwrap();
                }
                if line == "\r\n" { break; }
                head.push_str(&line);
            }
            let mut buf = vec![0; len];
            r.read_exact(&mut buf).unwrap();
            write!(s, "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}",
                   body.len()).unwrap();
            (head, String::from_utf8(buf).unwrap())
        });
        (url, h)
    }

    #[test]
    fn report_follows_the_contract() {
        let r = report_from(&bericht(), 1_796_400_000).unwrap();
        assert_eq!((r.app.as_str(), r.severity.as_str()), ("tacita", "WARNUNG"));
        assert_eq!(r.occurred_at, "2026-12-04T16:00:00Z");
        assert_eq!(r.report_id.len(), 36);
        assert_eq!(&r.report_id[14..15], "4", "UUID v4");
        assert_ne!(r.report_id, report_from(&bericht(), 0).unwrap().report_id);
        let json = serde_json::to_value(&r).unwrap();
        assert!(json.get("created").is_none(), "nur lokal");
        assert!(report_from(&serde_json::json!({}), 0).is_none());
    }

    #[test]
    fn delivered_report_returns_code_and_incident() {
        let (url, h) = server("201 Created", r#"{"code":"K7QM-XRT","incident":"7QK3M2-X4TD","severity":"WARNUNG"}"#);
        let r = report_from(&bericht(), 0).unwrap();
        assert_eq!(send(&url, "schluessel", &r), Ok(("K7QM-XRT".into(), "7QK3M2-X4TD".into())));
        let (head, body) = h.join().unwrap();
        assert!(head.starts_with("POST /api/reports/new "), "{head}");
        assert!(head.contains("Authorization: Bearer schluessel"), "{head}");
        let sent: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert_eq!(sent["fingerprint"], "engine.lesen.UnreadablePage");
        assert_eq!(sent["report_id"], r.report_id.as_str());
    }

    #[test]
    fn rejected_reports_are_dropped_and_busy_servers_retried() {
        let r = report_from(&bericht(), 0).unwrap();
        let (url, h) = server("401 Unauthorized", "{}");
        assert_eq!(send(&url, "falsch", &r), Err(Failure::Drop));
        h.join().unwrap();
        let (url, h) = server("429 Too Many Requests", "{}");
        assert_eq!(send(&url, "k", &r), Err(Failure::Retry));
        h.join().unwrap();
        // Kein Server: so wie ohne Internet
        let dead = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap();
        assert_eq!(send(&format!("http://{dead}"), "k", &r), Err(Failure::Retry));
    }

    #[test]
    fn queue_keeps_undelivered_reports_for_later() {
        let dir = std::env::temp_dir().join(format!("fraw-test-{}", uuid_v4()));
        let path = dir.join("q.json");
        let now = 1_796_400_000;
        let mut old = report_from(&bericht(), now - MAX_AGE_SECS - 1).unwrap();
        old.created = now - MAX_AGE_SECS - 1;
        enqueue(&path, old, now - MAX_AGE_SECS - 1);
        enqueue(&path, report_from(&bericht(), now).unwrap(), now);
        assert_eq!(load(&path).len(), 1, "älter als 30 Tage fliegt raus");
        let dead = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap();
        let res = deliver(&path, &format!("http://{dead}"), "k");
        assert_eq!(res[0].1, Outcome::NotReported);
        assert_eq!(res[0].1.line(), "Fehler Q9Z2-NTZ · noch nicht gemeldet");
        assert_eq!(load(&path).len(), 1, "bleibt für den nächsten Versuch");
        let (url, h) = server("200 OK", r#"{"code":"K7QM-XRT","incident":"7QK3M2-X4TD"}"#);
        let res = deliver(&path, &url, "k");
        h.join().unwrap();
        assert_eq!(res[0].1.line(), "Fehler K7QM-XRT · Vorfall 7QK3M2-X4TD");
        assert!(load(&path).is_empty());
        let _ = std::fs::remove_dir_all(dir);
    }
}
