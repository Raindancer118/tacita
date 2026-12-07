//! Dateien ins Fenster ziehen: sie werden in den Eingang kopiert. Die Originale bleiben, wo sie sind.

use std::path::{Path, PathBuf};

/// Falls die Engine noch keine Liste geschickt hat. Muss zu `SUPPORTED` in document.py passen.
pub const FALLBACK_FORMATS: &[&str] = &[".bmp", ".docx", ".gif", ".heic", ".heif", ".jpeg", ".jpg", ".pdf", ".png", ".tif", ".tiff", ".webp"];

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Imported {
    pub copied: usize,
    /// lag schon genauso im Eingang
    pub already: usize,
    /// Dateinamen, die Tacita nicht lesen kann
    pub skipped: Vec<String>,
    /// Dateinamen, die sich nicht kopieren ließen
    pub failed: Vec<String>,
    /// Namen neu angelegter Dateien, wenn Tacita sie selbst benannt hat (Bildschirmfoto)
    pub names: Vec<String>,
}

pub fn import(eingang: &Path, paths: &[PathBuf], formats: &[String]) -> Imported {
    let mut out = Imported::default();
    let readable = |p: &Path| {
        let ext = p.extension().map(|e| format!(".{}", e.to_string_lossy().to_lowercase())).unwrap_or_default();
        if formats.is_empty() { FALLBACK_FORMATS.contains(&ext.as_str()) } else { formats.contains(&ext) }
    };
    for path in paths {
        // schon im Eingang: nichts zu tun
        if path.starts_with(eingang) {
            out.already += 1;
            continue;
        }
        let name = path.file_name().map(PathBuf::from).unwrap_or_default();
        if path.is_dir() {
            for file in walk(path) {
                let rel = name.join(file.strip_prefix(path).unwrap_or(&file));
                copy_one(&file, &eingang.join(rel), &readable, &mut out);
            }
        } else {
            copy_one(path, &eingang.join(&name), &readable, &mut out);
        }
    }
    out
}

fn walk(dir: &Path) -> Vec<PathBuf> {
    let mut files = vec![];
    let Ok(entries) = std::fs::read_dir(dir) else { return files };
    let mut entries: Vec<_> = entries.flatten().collect();
    entries.sort_by_key(|e| e.file_name());
    for e in entries {
        let p = e.path();
        if e.file_name().to_string_lossy().starts_with('.') {
            continue; // .DS_Store, versteckte Ordner
        }
        if p.is_dir() {
            files.extend(walk(&p));
        } else {
            files.push(p);
        }
    }
    files
}

fn copy_one(src: &Path, target: &Path, readable: &dyn Fn(&Path) -> bool, out: &mut Imported) {
    let shown = src.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    if !readable(src) {
        out.skipped.push(shown);
        return;
    }
    let Some(target) = free_name(src, target) else {
        out.already += 1;
        return;
    };
    // Erst unter verstecktem Namen, dann umbenennen: die Eingangs-Überwachung sieht nie eine halbe Datei
    let part = target.with_file_name(format!(".{}.part", target.file_name().unwrap_or_default().to_string_lossy()));
    let ok = target.parent().is_some_and(|d| std::fs::create_dir_all(d).is_ok())
        && std::fs::copy(src, &part).is_ok()
        && std::fs::rename(&part, &target).is_ok();
    if ok {
        out.copied += 1;
    } else {
        let _ = std::fs::remove_file(&part);
        out.failed.push(shown);
    }
}

/// Was in der Zwischenablage liegt.
pub enum Clip {
    Image(egui::ColorImage),
    Files(Vec<PathBuf>),
    Nothing,
}

/// Liest die echte Zwischenablage: erst kopierte Dateien (Explorer), dann ein Bild (Bildschirmfoto).
pub fn read_clipboard() -> Clip {
    let Ok(mut cb) = arboard::Clipboard::new() else { return Clip::Nothing };
    if let Ok(files) = cb.get().file_list() {
        if !files.is_empty() {
            return Clip::Files(files);
        }
    }
    match cb.get_image() {
        Ok(img) => Clip::Image(egui::ColorImage::from_rgba_unmultiplied(
            [img.width, img.height], &img.bytes)),
        Err(_) => Clip::Nothing,
    }
}

/// Text aus der Zwischenablage, der nur aus vorhandenen Dateipfaden besteht (so kopieren Dateimanager unter
/// Linux). Sonst None: normaler Text ist keine Datei.
pub fn paths_in_text(text: &str) -> Option<Vec<PathBuf>> {
    let paths: Vec<PathBuf> = text.lines().map(str::trim).filter(|l| !l.is_empty() && !l.starts_with('#'))
        .map(|l| PathBuf::from(percent_decode(l.strip_prefix("file://").unwrap_or(l).trim_matches('"'))))
        .collect();
    (!paths.is_empty() && paths.iter().all(|p| p.is_absolute() && p.exists())).then_some(paths)
}

fn percent_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Some(v) = std::str::from_utf8(&b[i + 1..i + 3]).ok().and_then(|h| u8::from_str_radix(h, 16).ok()) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Ein Bild aus der Zwischenablage als »Bildschirmfoto.png« in den Eingang, bei Bedarf »Bildschirmfoto (2).png«.
pub fn save_image(eingang: &Path, img: &egui::ColorImage) -> Imported {
    let mut out = Imported::default();
    let name = "Bildschirmfoto.png".to_string();
    let part = eingang.join(format!(".{name}.part"));
    let rgba: Vec<u8> = img.pixels.iter().flat_map(|c| c.to_srgba_unmultiplied()).collect();
    let written = std::fs::create_dir_all(eingang).is_ok()
        && image::save_buffer_with_format(&part, &rgba, img.size[0] as u32, img.size[1] as u32,
                                          image::ExtendedColorType::Rgba8, image::ImageFormat::Png).is_ok();
    if !written {
        let _ = std::fs::remove_file(&part);
        out.failed.push(name);
        return out;
    }
    match free_name(&part, &eingang.join(&name)) {
        None => out.already += 1,
        Some(target) if std::fs::rename(&part, &target).is_ok() => {
            out.copied += 1;
            out.names.push(target.file_name().unwrap_or_default().to_string_lossy().into_owned());
        }
        Some(_) => out.failed.push(name),
    }
    let _ = std::fs::remove_file(&part);
    out
}

/// Freier Name im Eingang: »Brief.pdf«, sonst »Brief (2).pdf« usw. None, wenn dieselbe Datei schon da liegt.
fn free_name(src: &Path, target: &Path) -> Option<PathBuf> {
    let stem = target.file_stem().unwrap_or_default().to_string_lossy().into_owned();
    let ext = target.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    for n in 1.. {
        let candidate = if n == 1 { target.to_path_buf() } else { target.with_file_name(format!("{stem} ({n}){ext}")) };
        if !candidate.exists() {
            return Some(candidate);
        }
        if same_content(src, &candidate) {
            return None;
        }
    }
    unreachable!()
}

fn same_content(a: &Path, b: &Path) -> bool {
    let (Ok(ma), Ok(mb)) = (std::fs::metadata(a), std::fs::metadata(b)) else { return false };
    ma.len() == mb.len() && std::fs::read(a).ok() == std::fs::read(b).ok()
}

/// Ein Satz für die Meldung nach dem Ablegen.
pub fn summary(r: &Imported) -> String {
    let mut parts = vec![];
    match r.copied {
        0 => {}
        1 if r.names.len() == 1 => parts.push(format!("{} liegt jetzt im Eingang.", r.names[0])),
        1 => parts.push("1 Datei liegt jetzt im Eingang.".to_string()),
        n => parts.push(format!("{n} Dateien liegen jetzt im Eingang.")),
    }
    if r.already > 0 {
        parts.push(if r.already == 1 { "1 lag schon dort.".to_string() } else { format!("{} lagen schon dort.", r.already) });
    }
    if !r.skipped.is_empty() {
        let mut kinds: Vec<String> = r.skipped.iter()
            .map(|n| Path::new(n).extension().map(|e| format!(".{}", e.to_string_lossy().to_lowercase())).unwrap_or(n.clone()))
            .collect();
        kinds.sort();
        kinds.dedup();
        let n = r.skipped.len();
        parts.push(format!("{n} {} übersprungen, Tacita kann sie nicht lesen ({}).",
                           if n == 1 { "Datei" } else { "Dateien" }, kinds.join(", ")));
    }
    if !r.failed.is_empty() {
        parts.push(format!("Nicht kopiert: {}.", r.failed.join(", ")));
    }
    parts.join(" ")
}
