//! Start absichern: Protokoll, Fehlermeldung statt stillem Beenden, Rückfall auf OpenGL.
//!
//! Unter Windows ist Tacita ein Fensterprogramm ohne Konsole. Scheitert der Start (kein passender Grafikadapter
//! für wgpu, Absturz), sähe man sonst gar nichts. Ein winit-Fenster lässt sich pro Prozess nur einmal öffnen,
//! deshalb startet sich Tacita für den Rückfall selbst neu (TACITA_RENDERER=glow).

use std::io::Write;
use std::path::PathBuf;

pub const ENV: &str = "TACITA_RENDERER";

pub fn log_path() -> PathBuf {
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
    std::env::var(ENV).is_ok_and(|v| v == "glow")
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
    let body = format!("{text}\n\nDetails stehen in {}", log_path().display());
    let _ = rfd::MessageDialog::new()
        .set_title("Tacita konnte nicht starten")
        .set_description(body)
        .set_level(rfd::MessageLevel::Error)
        .show();
}

/// Absturz (panic): erst Rückfall versuchen, sonst Meldung zeigen.
pub fn install_panic_hook() {
    std::panic::set_hook(Box::new(|info| {
        let msg = format!("Absturz: {info}");
        log(&msg);
        if !retry_with_glow(&msg) {
            show_error(&msg);
        }
        std::process::exit(1);
    }));
}
