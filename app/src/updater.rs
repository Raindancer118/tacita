//! Auto-Update: einmal täglich bei GitHub nach einem neueren Release fragen, den Installer im Hintergrund laden,
//! gegen die mitveröffentlichte SHA-256-Prüfsumme prüfen und still installieren (Windows). Übertragen wird dabei
//! nur die Anfrage selbst, nie ein Dokument oder eine Einstellung.

use std::io::Read;
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

pub const API: &str = "https://api.github.com/repos/Raindancer118/tacita/releases/latest";
pub const SEITE: &str = "https://github.com/Raindancer118/tacita/releases/latest";

#[derive(Debug, Clone, PartialEq)]
pub struct Release {
    pub version: String,
    pub setup_url: String,
    pub setup_name: String,
    pub sha_url: String,
}

#[derive(Debug, Clone, PartialEq, Default)]
pub enum Status {
    #[default]
    Idle,
    Checking,
    Current,
    Downloading(f32),
    /// Installer geladen und geprüft, wartet auf Klick oder den nächsten Start
    Ready { version: String, path: PathBuf },
    /// Neue Version, aber hier keine automatische Installation (Linux) oder ohne Prüfsumme
    Available { version: String },
    Error(String),
}

fn parts(v: &str) -> Vec<u64> {
    v.trim_start_matches('v').split('.').map(|x| x.trim().parse().unwrap_or(0)).collect()
}

/// Ist `latest` neuer als `current`? (X.Y.Z, fehlende Stellen zählen als 0)
pub fn newer(current: &str, latest: &str) -> bool {
    let (mut a, mut b) = (parts(current), parts(latest));
    let n = a.len().max(b.len());
    a.resize(n, 0);
    b.resize(n, 0);
    b > a
}

/// Aus der Antwort der GitHub-API: Version, Installer und Prüfsummendatei. Ohne Prüfsumme kein Update.
pub fn parse_release(json: &serde_json::Value) -> Option<Release> {
    let version = json["tag_name"].as_str()?.trim_start_matches('v').to_string();
    let assets = json["assets"].as_array()?;
    let find = |pred: &dyn Fn(&str) -> bool| {
        assets.iter().find(|a| a["name"].as_str().is_some_and(pred))
            .and_then(|a| Some((a["name"].as_str()?.to_string(), a["browser_download_url"].as_str()?.to_string())))
    };
    let (setup_name, setup_url) = find(&|n: &str| n.starts_with("Tacita-Setup-") && n.ends_with(".exe"))?;
    let (_, sha_url) = find(&|n: &str| n == format!("{setup_name}.sha256"))?;
    Some(Release { version, setup_url, setup_name, sha_url })
}

pub fn sha256_file(path: &Path) -> std::io::Result<String> {
    let mut f = std::fs::File::open(path)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// Erste 64 Hex-Zeichen einer .sha256-Datei ("<hash>  <name>")
pub fn parse_sha(text: &str) -> Option<String> {
    let h = text.split_whitespace().next()?.to_lowercase();
    (h.len() == 64 && h.chars().all(|c| c.is_ascii_hexdigit())).then_some(h)
}

pub fn update_dir() -> PathBuf {
    dirs::data_local_dir().unwrap_or_else(std::env::temp_dir).join("Tacita").join("updates")
}

fn agent() -> ureq::Agent {
    ureq::AgentBuilder::new().timeout_connect(std::time::Duration::from_secs(15))
        .timeout_read(std::time::Duration::from_secs(60)).build()
}

pub fn check() -> Result<Option<Release>, String> {
    let json: serde_json::Value = agent().get(API).set("User-Agent", "Tacita-Updater")
        .set("Accept", "application/vnd.github+json").call().map_err(|e| e.to_string())?
        .into_json().map_err(|e| e.to_string())?;
    match parse_release(&json) {
        Some(r) if newer(env!("CARGO_PKG_VERSION"), &r.version) => Ok(Some(r)),
        Some(_) => Ok(None),
        // Release ohne Prüfsumme: Version trotzdem melden, aber nicht automatisch installieren
        None => match json["tag_name"].as_str() {
            Some(v) if newer(env!("CARGO_PKG_VERSION"), v) => Err(format!("NOSHA:{}", v.trim_start_matches('v'))),
            _ => Ok(None),
        },
    }
}

/// Lädt den Installer nach `dir`, prüft die Prüfsumme und gibt den Pfad zurück. Fehlerhafte Dateien werden gelöscht.
pub fn download(rel: &Release, dir: &Path, progress: impl Fn(f32)) -> Result<PathBuf, String> {
    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let sha_text = agent().get(&rel.sha_url).set("User-Agent", "Tacita-Updater").call().map_err(|e| e.to_string())?
        .into_string().map_err(|e| e.to_string())?;
    let want = parse_sha(&sha_text).ok_or("Prüfsummendatei unlesbar")?;
    let resp = agent().get(&rel.setup_url).set("User-Agent", "Tacita-Updater").call().map_err(|e| e.to_string())?;
    let total: u64 = resp.header("Content-Length").and_then(|v| v.parse().ok()).unwrap_or(0);
    let part = dir.join(format!("{}.part", rel.setup_name));
    let mut out = std::fs::File::create(&part).map_err(|e| e.to_string())?;
    let mut reader = resp.into_reader();
    let mut buf = vec![0u8; 1 << 16];
    let mut done = 0u64;
    loop {
        let n = reader.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        std::io::Write::write_all(&mut out, &buf[..n]).map_err(|e| e.to_string())?;
        done += n as u64;
        if total > 0 {
            progress(done as f32 / total as f32);
        }
    }
    drop(out);
    let got = sha256_file(&part).map_err(|e| e.to_string())?;
    if got != want {
        let _ = std::fs::remove_file(&part);
        return Err("Prüfsumme stimmt nicht, Download verworfen".into());
    }
    let dst = dir.join(&rel.setup_name);
    std::fs::rename(&part, &dst).map_err(|e| e.to_string())?;
    std::fs::write(dir.join(format!("{}.ok", rel.setup_name)), &want).map_err(|e| e.to_string())?;
    Ok(dst)
}

/// Ein fertig geprüfter Installer, der neuer ist als diese Version (wird beim Start installiert).
pub fn pending(dir: &Path) -> Option<(String, PathBuf)> {
    let mut best: Option<(String, PathBuf)> = None;
    for e in std::fs::read_dir(dir).ok()?.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        let Some(v) = name.strip_prefix("Tacita-Setup-").and_then(|n| n.strip_suffix(".exe")) else { continue };
        let ok = dir.join(format!("{name}.ok"));
        let fine = std::fs::read_to_string(&ok).ok()
            .is_some_and(|want| sha256_file(&e.path()).ok().as_deref() == Some(want.trim()));
        if fine && newer(env!("CARGO_PKG_VERSION"), v) && best.as_ref().is_none_or(|(b, _)| newer(b, v)) {
            best = Some((v.to_string(), e.path()));
        }
    }
    best
}

/// Alte Installer aufräumen (alles, was nicht neuer ist als diese Version).
pub fn cleanup(dir: &Path) {
    if let Ok(rd) = std::fs::read_dir(dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().to_string();
            let v = name.trim_start_matches("Tacita-Setup-").split(".exe").next().unwrap_or("").to_string();
            if !newer(env!("CARGO_PKG_VERSION"), &v) {
                let _ = std::fs::remove_file(e.path());
            }
        }
    }
}

/// Startet den Installer still. Er schließt nichts, die App beendet sich selbst; danach startet er Tacita neu.
pub fn launch(setup: &Path) -> std::io::Result<()> {
    std::process::Command::new(setup)
        .args(["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/UPDATE=1"])
        .spawn()
        .map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Echte Anfrage an GitHub: `cargo test -- --ignored live_check`
    #[test]
    #[ignore]
    fn live_check() {
        let r = check();
        println!("{r:?}");
        assert!(r.is_ok() || r.as_ref().is_err_and(|e| e.starts_with("NOSHA:")), "{r:?}");
    }

    #[test]
    fn version_order() {
        assert!(newer("0.4.0", "0.5.0"));
        assert!(newer("0.4.0", "0.4.1"));
        assert!(newer("0.9.9", "1.0.0"));
        assert!(newer("0.4", "v0.4.1"));
        assert!(!newer("0.5.0", "0.4.9"));
        assert!(!newer("0.4.0", "0.4.0"));
    }

    #[test]
    fn release_needs_installer_and_checksum() {
        let json = serde_json::json!({"tag_name": "0.5.0", "assets": [
            {"name": "Tacita-Kurzanleitung.pdf", "browser_download_url": "https://x/a.pdf"},
            {"name": "Tacita-Setup-0.5.0.exe", "browser_download_url": "https://x/s.exe"},
            {"name": "Tacita-Setup-0.5.0.exe.sha256", "browser_download_url": "https://x/s.sha256"}]});
        let r = parse_release(&json).unwrap();
        assert_eq!((r.version.as_str(), r.setup_url.as_str(), r.sha_url.as_str()), ("0.5.0", "https://x/s.exe", "https://x/s.sha256"));
        let without = serde_json::json!({"tag_name": "0.5.0", "assets": [
            {"name": "Tacita-Setup-0.5.0.exe", "browser_download_url": "https://x/s.exe"}]});
        assert!(parse_release(&without).is_none(), "ohne Prüfsumme wird nichts installiert");
    }

    #[test]
    fn checksum_and_pending_installer() {
        let dir = std::env::temp_dir().join(format!("tacita-upd-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let setup = dir.join("Tacita-Setup-99.0.0.exe");
        std::fs::write(&setup, b"installer").unwrap();
        let h = sha256_file(&setup).unwrap();
        assert_eq!(parse_sha(&format!("{h}  Tacita-Setup-99.0.0.exe\n")), Some(h.clone()));
        assert!(pending(&dir).is_none(), "ohne geprüfte Prüfsumme nicht installieren");
        std::fs::write(dir.join("Tacita-Setup-99.0.0.exe.ok"), &h).unwrap();
        assert_eq!(pending(&dir).map(|(v, _)| v), Some("99.0.0".to_string()));
        std::fs::write(&setup, b"manipuliert").unwrap();
        assert!(pending(&dir).is_none(), "nachträglich veränderte Datei wird nicht gestartet");
        let old = dir.join("Tacita-Setup-0.0.1.exe");
        std::fs::write(&old, b"alt").unwrap();
        cleanup(&dir);
        assert!(!old.exists() && setup.exists());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
