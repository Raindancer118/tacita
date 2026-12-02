//! Start absichern: Protokoll, Fehlermeldung statt stillem Beenden, Rückfall auf OpenGL.
//!
//! Unter Windows ist Tacita ein Fensterprogramm ohne Konsole. Scheitert der Start (kein passender Grafikadapter
//! für wgpu, Absturz), sähe man sonst gar nichts. Ein winit-Fenster lässt sich pro Prozess nur einmal öffnen,
//! deshalb startet sich Tacita für den Rückfall selbst neu (TACITA_RENDERER=glow).

use std::io::Write;
use std::path::PathBuf;

pub const ENV: &str = "TACITA_RENDERER";

pub fn log_path() -> PathBuf {
    if let Some(dir) = std::env::var_os("TACITA_LOG_DIR") {
        return PathBuf::from(dir).join("tacita.log");
    }
    dirs::data_local_dir().unwrap_or_else(std::env::temp_dir).join("Tacita").join("tacita.log")
}

/// Eine Zeile ins Protokoll (wird bei über 1 MB neu begonnen).
pub fn log(msg: &str) {
    let path = log_path();
    let _ = std::fs::create_dir_all(path.parent().unwrap());
    if std::fs::metadata(&path).is_ok_and(|m| m.len() > 1_000_000) {
        let _ = std::fs::remove_file(&path);
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&path) {
        let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "{secs} {msg}");
    }
}

pub fn wants_glow() -> bool {
    std::env::var(ENV).is_ok_and(|v| v == "glow") || std::env::var(FENSTER).is_ok_and(|v| v == "glow")
}

/// Ein zweiter Versuch mit OpenGL im eigenen Prozess. Gibt false zurück, wenn das schon der zweite Versuch war.
pub fn retry_with_glow(reason: &str) -> bool {
    if wants_glow() {
        return false;
    }
    log(&format!("wgpu gescheitert, Neustart mit OpenGL: {reason}"));
    match std::env::current_exe().and_then(|exe| std::process::Command::new(exe).env(ENV, "glow").spawn()) {
        Ok(_) => true,
        Err(e) => {
            log(&format!("Neustart nicht möglich: {e}"));
            false
        }
    }
}

/// Fehlermeldung für den Menschen, damit ein gescheiterter Start nie still bleibt.
pub fn show_error(text: &str) {
    log(&format!("Fehlermeldung: {text}"));
    if std::env::var("TACITA_KEINE_MELDUNG").is_ok() {
        return; // Selbsttest: ein Dialog würde ihn endlos blockieren
    }
    let body = format!("{text}\n\nDetails stehen in {}", log_path().display());
    let _ = rfd::MessageDialog::new()
        .set_title("Tacita konnte nicht starten")
        .set_description(body)
        .set_level(rfd::MessageLevel::Error)
        .show();
}

/// Als Fenster-Prozess unter einem Wächter gestartet? Dann meldet der Wächter Fehler, nicht das Fenster.
pub const FENSTER: &str = "TACITA_FENSTER";
pub const MARKE: &str = "TACITA_MARKE";

pub fn is_window_process() -> bool {
    std::env::var(FENSTER).is_ok()
}

/// Absturz (panic): im Fenster-Prozess nur protokollieren und beenden, der Wächter reagiert.
pub fn install_panic_hook() {
    std::panic::set_hook(Box::new(|info| {
        let msg = format!("Absturz: {info}");
        log(&msg);
        if !is_window_process() {
            show_error(&msg);
        }
        std::process::exit(3);
    }));
}

/// Wächter: startet das Fenster als eigenen Prozess und beobachtet ihn. Stirbt er, bevor ein Fenster offen ist,
/// egal wie hart (fehlende DLL, Absturz im Grafiktreiber), folgt ein zweiter Versuch mit OpenGL, danach eine
/// Fehlermeldung. Ein Absturz im Treiber reißt nur den Fenster-Prozess mit, der Wächter kann noch reden.
pub fn guard() -> i32 {
    let exe = match std::env::current_exe() {
        Ok(e) => e,
        Err(e) => {
            show_error(&format!("Programmpfad unbekannt: {e}"));
            return 1;
        }
    };
    let marker = log_path().with_file_name(format!("fenster-{}.ok", std::process::id()));
    let mut reasons = vec![];
    for renderer in ["wgpu", "glow"] {
        let _ = std::fs::remove_file(&marker);
        log(&format!("Wächter: starte Fenster mit {renderer}"));
        let status = std::process::Command::new(&exe).env(FENSTER, renderer).env(MARKE, &marker).status();
        let opened = marker.exists();
        let _ = std::fs::remove_file(&marker);
        match status {
            Ok(s) if s.success() => return 0,
            Ok(s) if opened => {
                log(&format!("Wächter: Fenster ({renderer}) nach dem Öffnen beendet mit {s}"));
                show_error(&format!("Tacita wurde unerwartet beendet ({s})."));
                return 1;
            }
            Ok(s) => reasons.push(format!("{renderer}: beendet mit {s}")),
            Err(e) => reasons.push(format!("{renderer}: {e}")),
        }
        log(&format!("Wächter: kein Fenster mit {renderer} ({})", reasons.last().unwrap()));
    }
    show_error(&format!("Tacita konnte kein Fenster öffnen. {}", reasons.join("; ")));
    1
}

/// Im Fenster-Prozess: Fenster ist offen, der Wächter darf nicht mehr auf andere Grafik umschalten.
pub fn mark_window_open() {
    log("Fenster geöffnet");
    if let Ok(path) = std::env::var(MARKE) {
        let _ = std::fs::write(path, b"ok");
    }
}
