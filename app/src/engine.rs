//! Startet die Python-Engine (`tacita engine <ordner>`) und spricht JSON-Zeilen über stdin/stdout.
//! Kein Netzwerk: die Engine ist ein Kindprozess.

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{Receiver, Sender, channel};

use crate::model::Event;

pub struct Engine {
    child: Child,
    stdin: ChildStdin,
    pub events: Receiver<Event>,
}

impl Engine {
    pub fn spawn(workspace: &Path, wake: impl Fn() + Send + 'static) -> Result<Engine, String> {
        let (program, mut args) = engine_command();
        args.push("engine".into());
        args.push(workspace.to_string_lossy().into_owned());
        let mut cmd = Command::new(&program);
        // stderr in eine Datei, nie in eine Pipe: eine ungelesene Pipe läuft voll und blockiert die Engine
        let err_log = crate::start::log_path().with_file_name("engine.log");
        let stderr = std::fs::create_dir_all(err_log.parent().unwrap())
            .and_then(|_| std::fs::File::create(&err_log))
            .map(Stdio::from)
            .unwrap_or_else(|_| Stdio::null());
        cmd.args(&args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(stderr);
        if let Some(tess) = bundled("tesseract", if cfg!(windows) { "tesseract.exe" } else { "tesseract" }) {
            cmd.env("TACITA_TESSERACT", tess);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: kein Konsolenfenster
        }
        let mut child = cmd.spawn().map_err(|e| {
            format!("Die Tacita-Engine konnte nicht gestartet werden ({}): {e}", program.display())
        })?;
        let stdin = child.stdin.take().ok_or("Kein Kanal zur Engine")?;
        let stdout = child.stdout.take().ok_or("Kein Kanal von der Engine")?;
        let (tx, rx): (Sender<Event>, Receiver<Event>) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                let ev = serde_json::from_str(&line)
                    .unwrap_or_else(|e| Event::Error { message: format!("Unlesbare Antwort der Engine: {e}") });
                if tx.send(ev).is_err() {
                    break;
                }
                wake();
            }
            let mut message = "Die Engine wurde beendet.".to_string();
            if let Some(reason) = last_error_line(&err_log) {
                message = format!("{message} {reason}");
            }
            crate::start::log(&format!("{message} (Details in {})", err_log.display()));
            let _ = tx.send(Event::Error { message });
            wake();
        });
        Ok(Engine { child, stdin, events: rx })
    }

    pub fn send(&mut self, cmd: serde_json::Value) {
        let _ = writeln!(self.stdin, "{cmd}");
        let _ = self.stdin.flush();
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        self.send(serde_json::json!({"cmd": "quit"}));
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        while std::time::Instant::now() < deadline {
            if let Ok(Some(_)) = self.child.try_wait() {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        let _ = self.child.kill();
    }
}

/// Letzte nicht leere Zeile aus dem stderr-Protokoll, bei Python der eigentliche Fehler unter dem Traceback.
fn last_error_line(path: &Path) -> Option<String> {
    // Die Engine ist zu diesem Zeitpunkt beendet oder gerade dabei, kurz warten, bis stderr geschrieben ist
    std::thread::sleep(std::time::Duration::from_millis(300));
    let bytes = std::fs::read(path).ok()?;
    let text = String::from_utf8_lossy(&bytes[bytes.len().saturating_sub(4096)..]).into_owned();
    let line = text.lines().map(str::trim).rfind(|l| !l.is_empty())?;
    Some(line.chars().take(300).collect())
}

/// Datei aus dem Installationsordner neben der Exe (vom Setup mitgeliefert).
fn bundled(dir: &str, file: &str) -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let p = exe.parent()?.join(dir).join(file);
    p.is_file().then_some(p)
}

/// Reihenfolge: TACITA_ENGINE (Entwicklung), die mitgelieferte Python-Laufzeit des Setups,
/// sonst `tacita` aus PATH oder dem uv-Tool-Ordner.
fn engine_command() -> (PathBuf, Vec<String>) {
    if let Ok(p) = std::env::var("TACITA_ENGINE") {
        let args = std::env::var("TACITA_ENGINE_ARGS")
            .map(|a| a.split_whitespace().map(String::from).collect())
            .unwrap_or_default();
        return (PathBuf::from(p), args);
    }
    if let Some(py) = bundled("engine", if cfg!(windows) { "python.exe" } else { "bin/python3" }) {
        return (py, vec!["-I".into(), "-m".into(), "tacita.cli".into()]);
    }
    let exe = if cfg!(windows) { "tacita.exe" } else { "tacita" };
    let mut candidates: Vec<PathBuf> = std::env::var_os("PATH")
        .map(|p| std::env::split_paths(&p).map(|d| d.join(exe)).collect())
        .unwrap_or_default();
    if let Some(home) = dirs::home_dir() {
        candidates.push(home.join(".local").join("bin").join(exe));
    }
    let found = candidates.into_iter().find(|p| p.is_file()).unwrap_or_else(|| PathBuf::from(exe));
    (found, vec![])
}
