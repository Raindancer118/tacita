//! Release Notes aus NEU.md (zur Bauzeit eingebettet): was seit der zuletzt gesehenen Version neu ist.

pub const NOTES: &str = include_str!("../../NEU.md");

#[derive(Debug, Clone, PartialEq)]
pub struct Release {
    pub version: String,
    pub items: Vec<String>,
}

/// Abschnitte »## X.Y.Z« mit Punkten »- …«, in der Reihenfolge der Datei (neueste oben).
pub fn parse(text: &str) -> Vec<Release> {
    let mut out: Vec<Release> = vec![];
    for line in text.lines() {
        if let Some(v) = line.strip_prefix("## ") {
            out.push(Release { version: v.trim().to_string(), items: vec![] });
        } else if let (Some(item), Some(last)) = (line.strip_prefix("- "), out.last_mut()) {
            last.items.push(item.trim().to_string());
        }
    }
    out
}

fn semver(v: &str) -> Option<(u64, u64, u64)> {
    let mut it = v.trim().split('.').map(|p| p.parse::<u64>().ok());
    Some((it.next()??, it.next()??, it.next()??))
}

/// Was neuer ist als `seen` und höchstens `current`, neueste zuerst. Ohne (lesbare) gesehene Version nur die
/// aktuelle: ein frisch installiertes Tacita soll nicht die ganze Geschichte zeigen.
pub fn since(all: &[Release], seen: Option<&str>, current: &str) -> Vec<Release> {
    let Some(cur) = semver(current) else { return vec![] };
    let seen = seen.and_then(semver);
    let mut out: Vec<Release> = all.iter()
        .filter(|r| semver(&r.version).is_some_and(|v| v <= cur && seen.map_or(v == cur, |s| v > s)))
        .cloned().collect();
    out.sort_by_key(|r| std::cmp::Reverse(semver(&r.version)));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const TEXT: &str = "# Neu in Tacita\n\nVorrede.\n\n## 0.7.0\n\n- Drei\n- Vier, mit Komma\n\n## 0.6.1\n\n- Zwei\n\n## 0.6.0\n\n- Eins\n";

    #[test]
    fn parses_sections_newest_first() {
        let all = parse(TEXT);
        assert_eq!(all.len(), 3);
        assert_eq!(all[0], Release { version: "0.7.0".into(), items: vec!["Drei".into(), "Vier, mit Komma".into()] });
        assert_eq!(all[2].items, vec!["Eins".to_string()]);
    }

    #[test]
    fn shows_everything_since_the_last_seen_version() {
        let all = parse(TEXT);
        let v = |r: Vec<Release>| r.into_iter().map(|r| r.version).collect::<Vec<_>>();
        assert_eq!(v(since(&all, Some("0.6.0"), "0.7.0")), ["0.7.0", "0.6.1"]);
        assert_eq!(v(since(&all, Some("0.7.0"), "0.7.0")), Vec::<String>::new(), "schon gesehen");
        assert_eq!(v(since(&all, None, "0.7.0")), ["0.7.0"], "noch nie gesehen: nur die aktuelle");
        assert_eq!(v(since(&all, Some("Unsinn"), "0.7.0")), ["0.7.0"]);
        assert_eq!(v(since(&all, Some("0.6.1"), "0.6.1")), Vec::<String>::new());
        assert_eq!(v(since(&all, Some("0.6.0"), "0.6.1")), ["0.6.1"], "Zukünftiges bleibt verborgen");
    }

    #[test]
    fn the_shipped_notes_cover_this_version() {
        let all = parse(NOTES);
        assert!(all.iter().any(|r| r.version == env!("CARGO_PKG_VERSION") && !r.items.is_empty()),
                "NEU.md braucht einen Abschnitt für {}", env!("CARGO_PKG_VERSION"));
    }
}
