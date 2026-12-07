//! Oberfläche ohne Engine: Ereignisse werden eingespielt, Klicks geprüft, Vorschaubilder gerendert.
//! TACITA_VORSCHAU=<ordner> speichert die Bilder als PNG.

use std::path::PathBuf;

use egui_kittest::Harness;
use egui_kittest::kittest::Queryable;
use tacita_app::app::{Page, TacitaApp};
use tacita_app::model::Event;

fn fixtures() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures")
}

fn ev(json: &str) -> Event {
    serde_json::from_str(json).unwrap()
}

fn app(page: Page, dark: bool) -> TacitaApp {
    let mut a = TacitaApp::detached(PathBuf::from("/home/tom/Dokumente/Tacita"), dark)
        .with_image_base(fixtures());
    a.page = page;
    for id in ["schwaerzen", "erkennung", "leistung"] {
        a.open_sections.insert(id.into());
    }
    a.feed(ev(r#"{"event":"ready","version":"0.1.0"}"#), 0.0);
    a.feed(ev(r#"{"event":"state","workspace":"/w","running":false,"inbox":6000,"persons":[],
        "terms":[{"text":"Praxis am Markt","category":"ORGANISATION"},{"text":"Dr. Kurt Wenzel","category":"PERSON"},
                 {"text":"Kreiskrankenhaus Ammerland","category":"ORGANISATION"}],
        "exceptions":["Weserland","Rastede"],"suggestions":[],
        "questions":[
          {"text":"Gesundheitszentrum Rastede","category":"ORGANISATION","docs":14,"doc":"a.pdf",
           "context":"Physiotherapie bei Jens Kowalczyk im »Gesundheitszentrum Rastede« zweimal wöchentlich"},
          {"text":"Hendlbein","category":"PERSON","docs":3,"doc":"b.pdf",
           "context":"… Befund vidiert von »Hendlbein« H., Oberarzt der Radiologie …"},
          {"text":"Opfing","category":"ORT","docs":1,"doc":"c.pdf",
           "context":"wohnhaft in »Opfing«, verheiratet, zwei Kinder"}],
        "documents":[
          {"doc":"2025/Befunde/Labor_0412.pdf","out":"2025/Befunde/Labor_0412","status":"PRÜFEN",
           "reasons":["Seite 2: viele unsichere Wörter (38 %), evtl. Handschrift"]},
          {"doc":"2024/Fotos/IMG_2231.jpg","out":"2024/Fotos/IMG_2231","status":"PRÜFEN",
           "reasons":["Seite 1: kaum lesbarer Text (Foto, Handschrift oder schlechter Scan)"]},
          {"doc":"2023/Briefe/Entlassbrief_KH.pdf","out":"2023/Briefe/Entlassbrief_KH","status":"OK","reasons":[]}],
        "options":{"datumsangaben":"behalten","organisationen":"schwaerzen","seltene_erkrankungen":"sehr_selten",
                   "ki_erkennung":true,"pruefung":"voll","prozesse":0,"sprachmodell.aktiv":true,"sprachmodell.quelle":"tacita","sprachmodell.stufe":"gemma4-26b",
                   "sprachmodell.adresse":"http://127.0.0.1:11434","sprachmodell.modell":"qwen3:8b","ocr":"auto",
                   "ki_modell":"urchade/gliner_multi_pii-v1","ki_zweitmodell":"LukasKunhardt/german-clinical-deid-base"}}"#), 0.0);
    a.feed(ev(r#"{"event":"hardware","recommended":"leistung",
        "hardware":{"summary":"16 Kerne · 31 GB Arbeitsspeicher · NVIDIA RTX 4070 (12 GB)","ollama_models":[],"cores_logical":16},
        "sprach_empfehlung":"gemma4-26b",
        "sprachstufen":[
          {"id":"qwen3-4b","name":"Qwen3 4B","gb":2.5,"passt":true,"tempo":"schnell","installiert":true},
          {"id":"gemma4-e4b","name":"Gemma 4 E4B","gb":5.2,"passt":true,"tempo":"schnell","installiert":false},
          {"id":"qwen3-8b","name":"Qwen3 8B","gb":5.0,"passt":true,"tempo":"schnell","installiert":false},
          {"id":"gemma4-12b","name":"Gemma 4 12B","gb":7.0,"passt":true,"tempo":"schnell","installiert":false},
          {"id":"gemma4-26b","name":"Gemma 4 26B (MoE)","gb":14.4,"passt":true,"tempo":"schnell","installiert":false,
           "sekunden_pro_seite":4.2,"warum":"Fand in der DeidSharp-Studie 96,8 %."},
          {"id":"gemma4-31b","name":"Gemma 4 31B","gb":17.7,"passt":false,"tempo":null,"installiert":false}],
        "profiles":[
          {"name":"leistung","title":"Maximale Leistung","description":"Am schnellsten, braucht am meisten Strom.",
           "options":{"prozesse":15,"ki_erkennung":true,"ki_modell":"urchade/gliner_multi_pii-v1","pruefung":"voll","sprachmodell.aktiv":true,"sprachmodell.modell":"qwen3:14b"},"hints":[]},
          {"name":"ausgewogen","title":"Ausgewogen","description":"Der Rechner bleibt nebenher gut benutzbar.",
           "options":{"prozesse":8,"ki_erkennung":true,"ki_modell":"urchade/gliner_multi_pii-v1","pruefung":"voll","sprachmodell.aktiv":true,"sprachmodell.modell":"qwen3:8b"},"hints":[]},
          {"name":"sparsam","title":"Energiesparend","description":"Gut für Akkubetrieb oder Läufe über Nacht.",
           "options":{"prozesse":4,"ki_erkennung":true,"ki_modell":"urchade/gliner_multi_pii-v1","pruefung":"voll","sprachmodell.aktiv":false},"hints":[]}],
        "ki_gpu":{"nvidia":true,"paket":false,"karte":false,"geraet":"cpu"},
        "ki_stufen":[
          {"id":"schnell","name":"Ein KI-Modell (GLiNER)","beschreibung":"Schneller, findet etwas weniger",
           "modelle":["urchade/gliner_multi_pii-v1"],"installed":true,"size_mb":1160,
           "options":{"ki_modell":"urchade/gliner_multi_pii-v1","ki_zweitmodell":""}},
          {"id":"gruendlich","name":"Zwei KI-Modelle (GLiNER und Klinik-Sprachmodell)","beschreibung":"Findet mehr, braucht länger",
           "modelle":["urchade/gliner_multi_pii-v1","LukasKunhardt/german-clinical-deid-base"],"installed":false,"size_mb":1600,
           "fehlt":["LukasKunhardt/german-clinical-deid-base"],"fehlt_mb":440,
           "options":{"ki_modell":"urchade/gliner_multi_pii-v1","ki_zweitmodell":"LukasKunhardt/german-clinical-deid-base"}}],
        "ki_modelle":[
          {"id":"urchade/gliner_multi_pii-v1","name":"GLiNER Multi PII","size_mb":1160,"languages":"Deutsch, Englisch und 4 weitere","note":"Standard","installed":true},
          {"id":"E3-JSI/gliner-multi-pii-domains-v1","name":"GLiNER Multi PII Domains","size_mb":2310,"languages":"Deutsch, Englisch und 7 weitere","note":"Größer","installed":false}]}"#), 0.0);
    a.feed(ev(r#"{"event":"phase","name":"schwaerzen","total":6000}"#), -3600.0);
    for (doc, status) in [("2023/Briefe/Entlassbrief_KH.pdf", "OK"), ("2024/Rechnungen/RE_2024_118.pdf", "OK"),
                          ("2025/Befunde/Labor_0412.pdf", "PRÜFEN"), ("2025/Befunde/MRT_Knie.pdf", "OK")] {
        a.feed(ev(&format!(r#"{{"event":"doc_done","doc":"{doc}","status":"{status}","reasons":[],"out":""}}"#)), 0.0);
    }
    a.feed(ev(r#"{"event":"progress","phase":"schwaerzen","done":1204,"total":6000,
                 "doc":"2025/Befunde/Arztbrief_Klinikum.pdf"}"#), 0.0);
    let preview = std::fs::read_to_string(fixtures().join("preview.json")).unwrap();
    let mut pv: serde_json::Value = serde_json::from_str(&preview).unwrap();
    pv["doc"] = "2025/Befunde/Arztbrief_Klinikum.pdf".into();
    a.feed(serde_json::from_value(pv).unwrap(), -10.0); // Balken schon fertig gezogen
    a.feed(ev(r#"{"event":"doc_done","doc":"2025/Befunde/Arztbrief_Klinikum.pdf","status":"OK","reasons":[],"out":""}"#), 0.0);
    a
}

fn harness(a: TacitaApp) -> Harness<'static, TacitaApp> {
    harness_sized(a, 920.0)
}

fn harness_sized(a: TacitaApp, height: f32) -> Harness<'static, TacitaApp> {
    let mut builder = Harness::builder().with_size(egui::vec2(1440.0, height)).with_pixels_per_point(1.0);
    if std::env::var("TACITA_VORSCHAU").is_ok() {
        builder = builder.wgpu(); // Bilder nur bei Bedarf, CI-Runner haben oft keine GPU
    }
    let mut h = builder.build_ui_state(|ui, app: &mut TacitaApp| app.show(ui), a);
    h.run_steps(3);
    h
}

fn save(h: &mut Harness<'static, TacitaApp>, name: &str) {
    if let Ok(dir) = std::env::var("TACITA_VORSCHAU") {
        let img = h.render().expect("Rendern fehlgeschlagen");
        std::fs::create_dir_all(&dir).unwrap();
        img.save(PathBuf::from(dir).join(format!("{name}.png"))).unwrap();
    }
}

#[test]
fn renders_all_pages_in_both_themes() {
    for (page, name) in [(Page::Live, "live"), (Page::Fragen, "rueckfragen"), (Page::Begriffe, "begriffe"),
                         (Page::Pruefliste, "pruefliste"), (Page::Einstellungen, "einstellungen")] {
        for dark in [true, false] {
            let mut h = harness(app(page, dark));
            save(&mut h, &format!("{name}-{}", if dark { "dunkel" } else { "hell" }));
        }
    }
}

#[test]
fn answering_a_question_sends_it_to_the_engine() {
    let mut a = app(Page::Fragen, true);
    a.feed(ev(r#"{"event":"done","summary":{"ok":5871,"pruefen":112,"fehler":0,"fragen":3}}"#), 0.0);
    let mut h = harness(a);
    h.get_all_by_label("Nicht schwärzen").next().unwrap().click();
    h.run_steps(2);
    let sent = &h.state().outbox;
    assert!(sent.iter().any(|c| c["cmd"] == "answer" && c["decision"] == "behalten"
        && c["text"] == "Gesundheitszentrum Rastede"), "{sent:?}");
    assert_eq!(h.state().model.state.questions.len(), 2);
    h.get_by_label("Antworten anwenden").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "start"));
}

#[test]
fn adding_a_term() {
    let mut h = harness(app(Page::Begriffe, false));
    h.get_all_by_role(egui::accesskit::Role::TextInput).next().unwrap().click();
    h.run_steps(2);
    h.get_all_by_role(egui::accesskit::Role::TextInput).next().unwrap().type_text("Hausarztpraxis Dr. Sommer");
    h.run_steps(2);
    h.get_by_label("Begriff hinzufügen").click();
    h.run_steps(2);
    let sent = &h.state().outbox;
    assert!(sent.iter().any(|c| c["cmd"] == "add_term" && c["text"] == "Hausarztpraxis Dr. Sommer"), "{sent:?}");
}

#[test]
fn navigation_and_stop() {
    let mut h = harness(app(Page::Live, true));
    h.get_by_label("Anhalten").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "stop"));
    assert!(h.query_by_label("Hält an …").is_some(), "sichtbare Rückmeldung bis die Engine bestätigt");
    assert!(h.query_by_label("Anhalten").is_none(), "kein zweiter Klick");
    h.get_by_label("Dokumente").click();
    h.run_steps(2);
    assert_eq!(h.state().page, Page::Pruefliste);
}


#[test]
fn doctors_can_be_kept_in_the_settings() {
    let mut h = harness_sized(app(Page::Einstellungen, true), 5000.0);
    let _ = h.get_by_label("Ärztinnen und Ärzte");
    // Reihenfolge: Geburtsdatum, Datumsangaben, Ärzte, Kliniken, Unterschriften, Codes
    let n = h.get_all_by_label("Behalten").count();
    h.get_all_by_label("Behalten").nth(n - 4).unwrap().click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "aerzte"
        && c["value"] == "behalten"), "{:?}", h.state().outbox);
}


#[test]
fn codes_can_be_kept_in_the_settings() {
    let mut h = harness_sized(app(Page::Einstellungen, true), 5000.0);
    let _ = h.get_by_label("QR- und Strichcodes");
    let n = h.get_all_by_label("Behalten").count();
    h.get_all_by_label("Behalten").nth(n - 1).unwrap().click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "codes"
        && c["value"] == "behalten"), "{:?}", h.state().outbox);
}


#[test]
fn settings_change_theme_and_options() {
    let mut h = harness_sized(app(Page::Einstellungen, true), 5000.0);
    save(&mut h, "einstellungen-ganz");
    h.get_by_label("Hell").click();
    h.run_steps(3);
    assert!(!h.state().dark, "Hell ist sofort aktiv");
    h.get_all_by_label("Schwärzen").nth(4).unwrap().click(); // nach Personen, Adressen, Kontakt, Nummern
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "datumsangaben"
        && c["value"] == "schwaerzen"), "{:?}", h.state().outbox);
    let _ = h.get_by_label("14,4 GB · läuft hier schnell, etwa 4,2 s je Seite · empfohlen für diesen Rechner\n\
                            Fand in der DeidSharp-Studie 96,8 %.");
    let _ = h.get_by_label("KI-Modelle");
    let _ = h.get_by_label("GLiNER und Klinik-Sprachmodell · Findet mehr, braucht länger");
    let _ = h.get_by_label("Gemma 4 26B (MoE)");
    assert!(h.get_all_by_label("Modell ist noch nicht heruntergeladen und installiert.").count() >= 1);
    h.get_by_label("Gemma 4 26B herunterladen (14,4 GB)").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "install_llm" && c["model"] == "gemma4-26b"));
    let _ = h.get_by_label("Ein Modell");
    let _ = h.get_by_label("Zwei Modelle");
    let _ = h.get_by_label("Automatisch wählen");
    let _ = h.get_by_label("KI auf der NVIDIA-Grafikkarte");
    let _ = h.get_by_label("Noch nicht heruntergeladen und installiert.");
    h.get_by_label("NVIDIA-Unterstützung herunterladen (≈ 2 GB)").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "install_ki_gpu"));
    let _ = h.get_by_label("Klinik-Sprachmodell");
    assert!(h.query_by_label("Klinik-Sprachmodell herunterladen (440 MB)").is_some(), "Klinik-Modell fehlt noch");
    assert!(h.get_all_by_label("Prozessorkerne").count() >= 2, "Zeile und Regler");
    h.get_all_by_label("Profil übernehmen").next().unwrap().click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "apply_profile"), "{:?}", h.state().outbox);
}

#[test]
fn first_start_offers_the_model_download_and_blocks_start() {
    let mut a = TacitaApp::detached(PathBuf::from("/home/tom/Dokumente/Tacita"), true);
    a.feed(ev(r#"{"event":"ready","version":"0.3.0"}"#), 0.0);
    a.feed(ev(r#"{"event":"state","workspace":"/w","running":false,"inbox":12,"terms":[],"exceptions":[],
                 "questions":[],"documents":[],"options":{"ki_modell":"urchade/gliner_multi_pii-v1"},
                 "ki_ready":false,"ki_missing":["urchade/gliner_multi_pii-v1","LukasKunhardt/german-clinical-deid-base"],
                 "ki_missing_mb":1600}"#), 0.0);
    let mut h = harness(a);
    save(&mut h, "ersteinrichtung");
    h.get_by_label("Schwärzen starten").click();
    h.run_steps(2);
    assert!(!h.state().outbox.iter().any(|c| c["cmd"] == "start"), "Start ohne Modell ist gesperrt");
    h.get_by_label("GLiNER und Klinik-Sprachmodell herunterladen (1,6 GB)").click();
    h.run_steps(2);
    let dl: Vec<_> = h.state().outbox.iter().filter(|c| c["cmd"] == "download_model").map(|c| c["model"].clone()).collect();
    assert_eq!(dl.len(), 2, "beide Modelle");
    assert!(h.query_by_label("GLiNER und Klinik-Sprachmodell herunterladen (1,6 GB)").is_none(), "während des Downloads kein zweiter Klick");
}


fn idle_app(dark: bool) -> TacitaApp {
    let mut a = TacitaApp::detached(PathBuf::from("/home/tom/Dokumente/Tacita"), dark).with_image_base(fixtures());
    a.feed(ev(r#"{"event":"ready","version":"0.4.0"}"#), 0.0);
    a.feed(ev(r#"{"event":"state","workspace":"/w","running":false,"inbox":61,"terms":[],"exceptions":[],
                 "questions":[],"documents":[{"doc":"2025/Arztbrief_Klinikum.pdf","out":"x","status":"OK"}]}"#), 0.0);
    a
}

#[test]
fn start_page_shows_page_thumbnails() {
    let mut a = idle_app(true);
    assert!(a.outbox.iter().any(|c| c["cmd"] == "inbox"), "{:?}", a.outbox);
    let docs: Vec<String> = ["2025/Arztbrief_Klinikum.pdf", "2025/Befund_Labor.pdf", "Rechnung_Praxis.pdf",
                             "Entlassbrief.pdf", "MRT_Knie.pdf", "Ueberweisung.pdf", "Kaputt.pdf"]
        .iter().enumerate()
        .map(|(i, d)| format!(r#"{{"doc":"{d}","image":"{}","pages":{}}}"#,
                              if *d == "Kaputt.pdf" { "" } else { "preview.png" }, i % 3 + 1))
        .collect();
    a.feed(ev(&format!(r#"{{"event":"inbox","docs":[{}],"total":61,"more":54}}"#, docs.join(","))), 0.0);
    let mut h = harness(a);
    save(&mut h, "startseite-dunkel");
    assert!(h.query_by_label("Im Eingang").is_some());
    assert!(h.query_by_label("Rechnung_Praxis.pdf").is_some());
    assert!(h.query_by_label("und 54 weitere").is_some());
    let mut light = harness(idle_app(false));
    light.state_mut().feed(ev(&format!(r#"{{"event":"inbox","docs":[{}],"total":61,"more":54}}"#, docs.join(","))), 0.0);
    light.run_steps(2);
    save(&mut light, "startseite-hell");
}

fn running_app() -> TacitaApp {
    let mut a = idle_app(true);
    a.feed(ev(r#"{"event":"phase","name":"lesen","total":61}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"lesen","done":12,"total":61,"doc":"2025/Arztbrief_Klinikum.pdf"}"#), 0.0);
    a
}

#[test]
fn live_view_shows_every_phase() {
    // Lesen: Scanlinie
    let mut a = running_app();
    a.feed(ev(r#"{"event":"focus","phase":"lesen","doc":"2025/Arztbrief_Klinikum.pdf",
                 "pages":[{"page":0,"image":"preview.png","boxes":[],
                           "rules":[[0.083,0.6,0.3,0.62,"TELEFON"],[0.4,0.6,0.7,0.62,"EMAIL"],
                                    [0.3,0.2,0.42,0.215,"GEBURTSDATUM"]]}]}"#), 0.0);
    let mut h = harness(a);
    h.run_steps(40);
    assert!(h.query_by_label("Wird gelesen").is_some());
    assert!(h.query_by_label("Feste Regeln: 3 Stellen").is_some());
    assert!(h.query_by_label_contains("12 von 61").is_some(), "Zählung steht über dem Fortschrittsbalken");
    save(&mut h, "live-lesen");

    // KI: grüne Rahmen, dazu »Modell wird geladen«
    let preview: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(fixtures().join("preview.json")).unwrap()).unwrap();
    let mut a = running_app();
    a.feed(ev(r#"{"event":"phase","name":"ki","total":61}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"ki","done":30,"total":61,"doc":"2025/Arztbrief_Klinikum.pdf"}"#), 0.0);
    a.feed(ev(r#"{"event":"detail","text":"Klinik-Sprachmodell wird geladen"}"#), 0.0);
    let boxes: Vec<serde_json::Value> = preview["boxes"].as_array().unwrap().iter()
        .map(|b| serde_json::json!([b[0], b[1], b[2], b[3], "PERSON"])).collect();
    a.feed(serde_json::from_value(serde_json::json!({"event":"focus","phase":"ki","doc":"2025/Arztbrief_Klinikum.pdf",
        "pages":[{"page":0,"image":"preview.png","boxes":boxes}]})).unwrap(), -10.0);
    let mut h = harness(a);
    assert!(h.query_by_label("Klinik-Sprachmodell wird geladen").is_some());
    assert!(h.query_all_by_label("KI-Erkennung").count() >= 2, "Fortschritt und Seitenleiste");
    save(&mut h, "live-ki");

    // Schwärzen: mitten im Textmarker-Strich
    let mut a = running_app();
    a.feed(ev(r#"{"event":"phase","name":"schwaerzen","total":61}"#), 0.0);
    let mut pv = preview.clone();
    pv["doc"] = "2025/Arztbrief_Klinikum.pdf".into();
    a.feed(serde_json::from_value(pv).unwrap(), 0.0);
    let mut h = harness(a);
    save(&mut h, "live-textmarker-anfang");
    h.run_steps(6);
    save(&mut h, "live-textmarker-mitte");
    h.run_steps(35);
    assert!(h.query_by_label("Geschwärzt").is_some());
    save(&mut h, "live-textmarker");
}

#[test]
fn whitelist_can_be_extended_and_shows_the_builtin_words() {
    let mut a = app(Page::Begriffe, true);
    let words: Vec<String> = ["*ologie", "*ologisch*", "*iatrie", "*medizin", "*chirurgie", "internist*", "orthopäd*",
        "*therapie", "*therapeut*", "klinik", "poliklinik", "intensivstation", "notaufnahme", "*arzt", "*ärztin",
        "pflegedienstleitung", "stationsleitung", "krankenschwester", "physiotherapeut*", "kommissarisch*",
        "stellvertretend*", "geschäftsführend*", "sozialdienst", "konservative", "essentielle"]
        .iter().cycle().take(80).map(|s| s.to_string()).collect();
    a.model.state.fachwoerter = words;
    let mut h = harness_sized(a, 1600.0);
    save(&mut h, "begriffe-whitelist");
    assert!(h.query_by_label("Mitgeliefert: Fachwörter (80)").is_some());
    h.get_all_by_role(egui::accesskit::Role::TextInput).nth(1).unwrap().click();
    h.run_steps(2);
    h.get_all_by_role(egui::accesskit::Role::TextInput).nth(1).unwrap().type_text("Infektiologie");
    h.run_steps(2);
    h.get_by_label("Nie schwärzen hinzufügen").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "add_exception" && c["text"] == "Infektiologie"),
            "{:?}", h.state().outbox);
}


#[test]
fn turbo_switch_toggles_the_override() {
    let mut h = harness(idle_app(true));
    h.get_by_label("Turbo").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "turbo" && c["value"] == true),
            "{:?}", h.state().outbox);
    let mut a = idle_app(true);
    a.model.state.options.insert("turbo".into(), serde_json::json!(true));
    let mut h = harness(a);
    save(&mut h, "turbo-an");
    h.get_by_label("Turbo an").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["key"] == "turbo" && c["value"] == false));
}


#[test]
fn parallel_phases_show_side_by_side() {
    let mut a = running_app();
    a.feed(ev(r#"{"event":"phase","name":"sprachmodell","total":61}"#), 0.0);
    a.feed(ev(r#"{"event":"phase","name":"ki","total":61}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"ki","done":40,"total":61,"doc":"a.pdf"}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"sprachmodell","done":9,"total":61,"doc":"b.pdf"}"#), 0.0);
    a.feed(ev(r#"{"event":"detail","text":"Sprachmodell liest b.pdf, Seite 2"}"#), 0.0);
    let mut h = harness(a);
    save(&mut h, "live-parallel");
    assert!(h.query_by_label_contains("40 von 61").is_some());
    assert!(h.query_by_label_contains("9 von 61").is_some());
    assert!(h.query_by_label("Sprachmodell liest b.pdf, Seite 2").is_some());
}

#[test]
fn ki_slider_stays_on_fast_when_the_second_model_is_off() {
    let mut a = app(Page::Einstellungen, true);
    // Die Engine schickt ein leeres Zweitmodell als null
    a.model.state.options.insert("ki_zweitmodell".into(), serde_json::Value::Null);
    let h = harness_sized(a, 2200.0);
    assert!(h.query_by_label("GLiNER · Schneller, findet etwas weniger").is_some(),
            "Regler springt nicht auf »Zwei KI-Modelle«");
}


#[test]
fn finished_parallel_phase_disappears() {
    let mut a = running_app();
    a.feed(ev(r#"{"event":"phase","name":"sprachmodell","total":15}"#), 0.0);
    a.feed(ev(r#"{"event":"phase","name":"ki","total":15}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"ki","done":15,"total":15,"doc":"a.pdf"}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"sprachmodell","done":7,"total":15,"doc":"b.pdf"}"#), 0.0);
    let h = harness(a);
    assert!(h.query_by_label("KI-Erkennung").is_none(), "fertige KI-Zeile ist weg");
    assert!(h.query_by_label_contains("7 von 15").is_some());
}


#[test]
fn every_kind_of_data_and_the_mode_can_be_chosen() {
    let mut h = harness_sized(app(Page::Einstellungen, true), 2800.0);
    save(&mut h, "einstellungen-schwaerzen");
    h.get_by_label("Nur Tag").click();
    h.run_steps(2);
    h.get_by_label("Vorwahl behalten").click();
    h.run_steps(2);
    h.get_by_label("Aggressiv").click();
    h.run_steps(2);
    let sent = &h.state().outbox;
    for (key, value) in [("geburtsdatum", "tag"), ("telefon", "vorwahl"), ("modus", "aggressiv")] {
        assert!(sent.iter().any(|c| c["key"] == key && c["value"] == value), "{key}: {sent:?}");
    }
}


/// Editor mit dem Labor-Fixture: Funde aus preview.json, Wörter an denselben Stellen
fn editor_harness() -> Harness<'static, TacitaApp> {
    let mut a = app(Page::Pruefliste, true);
    a.feed(ev(r#"{"event":"done","summary":{"ok":1,"pruefen":2,"fehler":0}}"#), 0.0);
    let mut h = harness(a);
    h.get_all_by_label("Labor_0412.pdf").next().unwrap().click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "doc_detail"), "{:?}", h.state().outbox);
    let preview: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(fixtures().join("preview.json")).unwrap()).unwrap();
    let raw = preview["boxes"].as_array().unwrap();
    let names = ["Praxis", "Kurt", "Wenzel", "Hendlbein", "Rastede"];
    let boxes: Vec<serde_json::Value> = raw.iter().enumerate()
        .map(|(i, b)| serde_json::json!({"key": format!("0:layer:{i}"), "rect": [b[0], b[1], b[2], b[3]],
                                         "label": b[4], "category": if i % 2 == 0 { "PERSON" } else { "ADRESSE" },
                                         "text": names[i % names.len()], "frei": i == 0, "unsicher": i == 2})).collect();
    let words: Vec<serde_json::Value> = raw.iter().enumerate()
        .map(|(i, b)| serde_json::json!([names[i % names.len()], b[0], b[1], b[2], b[3]])).collect();
    h.state_mut().feed(serde_json::from_value(serde_json::json!({"event": "doc_detail", "doc": "2025/Befunde/Labor_0412.pdf",
        "pages": [{"page": 0, "image": "preview.png", "boxes": boxes, "words": words, "manuell": []},
                  {"page": 1, "image": "preview.png", "boxes": [], "words": [], "manuell": []}]})).unwrap(), 0.0);
    h.run_steps(4);
    h
}

fn editor(h: &Harness<'static, TacitaApp>) -> tacita_app::editor::Editor {
    h.state().model.editor.clone().unwrap()
}

fn key(h: &mut Harness<'static, TacitaApp>, k: egui::Key, modifiers: egui::Modifiers) {
    h.key_press_modifiers(modifiers, k);
    h.run_steps(2);
}

/// Mitte der Zeichenfläche in Bildschirmpunkten: zwischen Miniaturen und rechter Spalte
fn canvas_point(fx: f32, fy: f32) -> egui::Pos2 {
    // Inhaltsbereich: 252 Seitenleiste + 32 Rand, rechts 32 Rand; Miniaturen 120 + 16, Spalte 300 + 16
    let left = 252.0 + 32.0 + 120.0 + 16.0;
    let right = 1440.0 - 32.0 - 300.0 - 16.0;
    egui::pos2(left + (right - left) * fx, 64.0 + 12.0 + 44.0 + 12.0 + (920.0 - 200.0) * fy)
}

fn drag(h: &mut Harness<'static, TacitaApp>, from: egui::Pos2, to: egui::Pos2) {
    h.event(egui::Event::PointerMoved(from));
    h.run_steps(1);
    h.event(egui::Event::PointerButton { pos: from, button: egui::PointerButton::Primary, pressed: true,
                                         modifiers: Default::default() });
    h.run_steps(1);
    for i in 1..=6 {
        h.event(egui::Event::PointerMoved(from + (to - from) * (i as f32 / 6.0)));
        h.run_steps(1);
    }
    h.event(egui::Event::PointerButton { pos: to, button: egui::PointerButton::Primary, pressed: false,
                                         modifiers: Default::default() });
    h.run_steps(2);
}

#[test]
fn editor_releases_a_box_and_adds_an_own_one() {
    let mut h = editor_harness();
    save(&mut h, "bearbeiten");
    assert!(editor(&h).frei.contains("0:layer:0"));
    assert!(h.query_by_label("Geändert").is_none(), "frisch geladen ist nichts geändert");
    h.state_mut().model.editor.as_mut().unwrap().toggle("0:layer:3");
    h.state_mut().model.editor.as_mut().unwrap().add_box(0, [0.1, 0.5, 0.4, 0.52]);
    h.run_steps(2);
    assert!(h.query_by_label("Geändert").is_some());
    assert!(h.query_by_label("1 eigener Balken").is_some());
    h.get_by_label("Speichern").click();
    h.run_steps(2);
    let sent = &h.state().outbox;
    let set = sent.iter().find(|c| c["cmd"] == "set_manual").expect("set_manual");
    assert_eq!(set["frei"], serde_json::json!(["0:layer:0", "0:layer:3"]));
    assert_eq!(set["hinzu"].as_array().unwrap().len(), 1);
    assert_eq!(set["apply"], true, "Speichern schreibt die Datei direkt");
    assert!(!sent.iter().any(|c| c["cmd"] == "start"), "kein voller Lauf mit allen Modellen");
    assert_eq!(h.state().page, Page::Bearbeiten, "man bleibt im Editor");
    assert!(h.query_by_label("Wird gespeichert").is_some());
    h.state_mut().feed(ev(r#"{"event":"manual_applied","doc":"2025/Befunde/Labor_0412.pdf","status":"OK","reasons":[],
        "out":"2025/Befunde/Labor_0412"}"#), 1.0);
    h.run_steps(2);
    save(&mut h, "bearbeiten-gespeichert");
    assert!(h.query_by_label("Gespeichert").is_some());
    assert!(h.query_by_label("Ergebnis öffnen").is_some());
}

#[test]
fn editor_save_follows_a_full_run_when_the_engine_needs_one() {
    let mut h = editor_harness();
    h.state_mut().model.editor.as_mut().unwrap().add_box(0, [0.2, 0.8, 0.4, 0.85]);
    h.run_steps(2);
    key(&mut h, egui::Key::S, egui::Modifiers::COMMAND);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_manual" && c["apply"] == true));
    h.state_mut().feed(ev(r#"{"event":"phase","name":"lesen","total":1}"#), 1.0);
    h.run_steps(2);
    assert_eq!(h.state().page, Page::Live);
}

#[test]
fn editor_draws_a_box_by_dragging_and_undoes_it() {
    let mut h = editor_harness();
    // unten auf der Seite, wo das Fixture keine Funde hat
    drag(&mut h, canvas_point(0.3, 0.8), canvas_point(0.6, 0.85));
    assert_eq!(editor(&h).hinzu.len(), 1, "Ziehen legt einen Balken an");
    save(&mut h, "bearbeiten-gezogen");
    key(&mut h, egui::Key::Z, egui::Modifiers::COMMAND);
    assert!(editor(&h).hinzu.is_empty(), "Strg+Z nimmt ihn zurück");
    key(&mut h, egui::Key::Z, egui::Modifiers::COMMAND | egui::Modifiers::SHIFT);
    assert_eq!(editor(&h).hinzu.len(), 1, "Strg+Umschalt+Z holt ihn wieder");
}

#[test]
fn editor_moves_a_selected_box_with_the_keyboard_and_deletes_it() {
    let mut h = editor_harness();
    h.state_mut().model.editor.as_mut().unwrap().add_box(0, [0.2, 0.8, 0.4, 0.85]);
    h.state_mut().model.editor.as_mut().unwrap().selected = Some(0);
    h.run_steps(2);
    key(&mut h, egui::Key::ArrowRight, egui::Modifiers::SHIFT);
    let r = editor(&h).hinzu[0].1;
    assert!((r[0] - 0.21).abs() < 1e-4 && (r[2] - 0.41).abs() < 1e-4, "{r:?}");
    key(&mut h, egui::Key::Delete, egui::Modifiers::NONE);
    assert!(editor(&h).hinzu.is_empty());
}

#[test]
fn editor_tools_and_result_view_switch_by_key() {
    let mut h = editor_harness();
    key(&mut h, egui::Key::T, egui::Modifiers::NONE);
    assert_eq!(editor(&h).tool, tacita_app::editor::Tool::Textmarker);
    key(&mut h, egui::Key::E, egui::Modifiers::NONE);
    assert_eq!(editor(&h).tool, tacita_app::editor::Tool::Radierer);
    key(&mut h, egui::Key::O, egui::Modifiers::NONE);
    assert!(editor(&h).ergebnis);
    save(&mut h, "bearbeiten-ergebnis");
    key(&mut h, egui::Key::PageDown, egui::Modifiers::NONE);
    assert_eq!(editor(&h).current(), 1);
}

#[test]
fn editor_search_redacts_every_hit_and_can_go_batch_wide() {
    let mut h = editor_harness();
    h.get_by_label("Suchen und schwärzen").click();
    h.run_steps(1);
    h.get_by_label("Suchen und schwärzen").type_text("Wenzl");
    h.run_steps(3);
    let hits = editor(&h).hits().len();
    assert!(hits >= 2, "Tippfehler findet trotzdem: {hits}");
    save(&mut h, "bearbeiten-suche");
    h.get_by_label(&format!("{hits} Treffer schwärzen")).click();
    h.run_steps(2);
    assert_eq!(editor(&h).hinzu.len(), hits);
    h.get_by_label("In allen Dokumenten schwärzen").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "add_term" && c["text"] == "Wenzl"));
}

#[test]
fn editor_jumps_to_unsure_findings_and_releases_a_category() {
    let mut h = editor_harness();
    key(&mut h, egui::Key::U, egui::Modifiers::NONE);
    assert_eq!(editor(&h).focus, Some((0, "0:layer:2".to_string())));
    assert!(h.query_by_label("Die KI ist sich hier nicht sicher").is_some());
    h.get_all_by_label("Alle freigeben").next().unwrap().click();
    h.run_steps(2);
    // Überblick ist alphabetisch, Adressen stehen oben
    let e = editor(&h);
    assert!(e.pages[0].boxes.iter().filter(|b| b.category == "ADRESSE").all(|b| e.frei.contains(&b.key)));
    assert!(!e.pages[0].boxes.iter().filter(|b| b.category == "PERSON").all(|b| e.frei.contains(&b.key)));
}

#[test]
fn editor_discard_needs_a_second_click_and_keeps_unsaved_work_when_reopened() {
    let mut h = editor_harness();
    h.state_mut().model.editor.as_mut().unwrap().add_box(0, [0.2, 0.8, 0.4, 0.85]);
    h.run_steps(2);
    h.get_by_label("← Dokumente").click();
    h.run_steps(2);
    h.get_all_by_label("Labor_0412.pdf").next().unwrap().click();
    h.run_steps(2);
    assert_eq!(editor(&h).hinzu.len(), 1, "Hin und zurück verliert nichts");
    h.get_by_label("Verwerfen").click();
    h.run_steps(2);
    assert!(h.state().model.editor.is_some(), "erster Klick fragt nur nach");
    let asked = h.state().outbox.iter().filter(|c| c["cmd"] == "doc_detail").count();
    h.get_by_label("Wirklich verwerfen?").click();
    h.run_steps(2);
    assert!(h.state().model.editor.is_none(), "lädt den gespeicherten Stand neu");
    assert_eq!(h.state().page, Page::Bearbeiten);
    assert_eq!(h.state().outbox.iter().filter(|c| c["cmd"] == "doc_detail").count(), asked + 1);
}


#[test]
fn settings_sections_fold_with_a_summary() {
    let mut a = app(Page::Einstellungen, true);
    a.open_sections.clear();
    a.model.state.options.insert("geburtsdatum".into(), serde_json::json!("tag"));
    a.model.state.options.insert("modus".into(), serde_json::json!("aggressiv"));
    let mut h = harness(a);
    save(&mut h, "einstellungen-zu");
    assert!(h.query_by_label("Namen von Personen").is_none(), "zugeklappt");
    h.get_by_label("Was geschwärzt wird").click();
    h.run_steps(2);
    assert!(h.query_by_label("Namen von Personen").is_some(), "aufgeklappt");
}

#[test]
fn long_download_error_stays_inside_the_window() {
    // So kam es in der Win11-VM an: Traceback-Ende mit langen Pfaden, Banner lief rechts aus dem Fenster
    let mut a = idle_app(true);
    a.feed(ev(r#"{"event":"download","model":"LukasKunhardt/german-clinical-deid-base","status":"fehler",
        "message":"Data\\Local\\Programs\\Tacita\\engine\\Lib\\site-packages\\tacita\\ner.py\", line 100, in download\n    GLiNER.from_pretrained(model_name)\n  File \"C:\\Users\\tom\\AppData\\Local\\Programs\\Tacita\\engine\\Lib\\site-packages\\gliner\\model.py\", line 7257, in from_pretrained\n    raise FileNotFoundError(f\"No config file found in {model_dir}\")\nFileNotFoundError: No config file found in C:\\Users\\tom\\.cache\\huggingface\\hub\\models--LukasKunhardt--german-clinical-deid-base\\snapshots\\5b717ddf0123456789abcdef0123456789abcdef\n"}"#), 0.0);
    let mut h = harness(a);
    save(&mut h, "downloadfehler");
    let shown = h.get_by_label_contains("Download von LukasKunhardt/german-clinical-deid-base fehlgeschlagen");
    let text = shown.value().or_else(|| egui_kittest::kittest::NodeT::accesskit_node(&shown).label()).unwrap_or_default();
    assert!(text.contains("FileNotFoundError: No config file found"), "{text}");
    assert!(!text.contains("Traceback") && !text.contains("line 7257"), "nur die Fehlerzeile: {text}");
    let right = shown.rect().max.x.max(h.get_by_label("Engine neu starten").rect().max.x);
    assert!(right <= 1440.0, "Banner endet bei x={right}, Fenster ist 1440 breit");
}

#[test]
fn placeholders_from_the_engine_are_shown_with_single_brackets() {
    // Die Engine schickt die Platzhalter so, wie sie im Text stehen: [ADRESSE_4]. Die App machte [[ADRESSE_4]] daraus.
    use tacita_app::model::placeholder_text;
    assert_eq!(placeholder_text("[ADRESSE_4]"), "[ADRESSE_4]");
    assert_eq!(placeholder_text("ADRESSE_4"), "[ADRESSE_4]");
    assert_eq!(placeholder_text("[GESCHWAERZT]"), "[GESCHWAERZT]");
}

#[test]
fn update_search_button_works_even_with_auto_update_off() {
    // Am Telefon: »Einstellungen, ganz unten, Nach Updates suchen« muss immer gehen, auch ohne Automatik
    use tacita_app::updater::Status;
    let mut a = app(Page::Einstellungen, true);
    a.auto_update = false;
    let mut h = harness_sized(a, 5000.0); // der Knopf steht ganz unten
    h.get_by_label("Nach Updates suchen").click();
    h.run_steps(2);
    assert!(h.state().update_requested, "Klick fordert eine Suche an");

    h.state_mut().update_requested = false;
    *h.state().update.lock().unwrap() = Status::Downloading(0.4);
    h.run_steps(2);
    save(&mut h, "einstellungen-update-laedt");
    let _ = h.get_by_label_contains("Lädt die neue Version (40 %)");
    h.get_by_label("Nach Updates suchen").click();
    h.run_steps(2);
    assert!(!h.state().update_requested, "während des Downloads gesperrt");
}

#[test]
fn ready_update_only_promises_the_next_start_when_automatic() {
    use tacita_app::updater::Status;
    for auto in [true, false] {
        let mut a = idle_app(true);
        a.auto_update = auto;
        *a.update.lock().unwrap() = Status::Ready { version: "9.9.9".into(), path: "setup.exe".into() };
        let h = harness(a);
        let _ = h.get_by_label("Update installieren und neu starten");
        assert_eq!(h.query_by_label_contains("beim nächsten Start").is_some(), auto, "auto_update = {auto}");
    }
}

#[test]
fn spinner_line_says_what_the_engine_is_doing() {
    let mut a = running_app();
    a.feed(ev(r#"{"event":"activity","text":"Schwer lesbare Seite: bereitet das Bild auf und liest neu · Befund.pdf"}"#), 0.0);
    let h = harness(a);
    let _ = h.get_by_label("Schwer lesbare Seite: bereitet das Bild auf und liest neu · Befund.pdf");
}

#[test]
fn release_notes_show_once_after_an_update() {
    use tacita_app::neu::Release;
    let mut a = idle_app(true);
    a.news = vec![
        Release { version: "0.7.0".into(), items: vec!["Blasse Scans werden jetzt gelesen.".into()] },
        Release { version: "0.6.1".into(), items: vec!["Knopf Nach Updates suchen.".into()] },
    ];
    let mut h = harness(a);
    save(&mut h, "neuigkeiten");
    let _ = h.get_by_label("Neu seit dem letzten Update");
    let _ = h.get_by_label_contains("Blasse Scans werden jetzt gelesen.");
    let _ = h.get_by_label_contains("Knopf Nach Updates suchen.");
    h.get_by_label("Ausblenden").click();
    h.run_steps(2);
    assert!(h.query_by_label_contains("Blasse Scans").is_none());
    assert_eq!(h.state().seen_version.as_deref(), Some(env!("CARGO_PKG_VERSION")));

    h.state_mut().page = Page::Einstellungen;
    h.run_steps(2);
    h.get_by_label("Was ist neu").click();
    h.run_steps(2);
    let _ = h.get_by_label_contains(&format!("Neu in Tacita {}", env!("CARGO_PKG_VERSION")));
}

#[test]
fn error_reports_to_fraw_are_on_by_default_and_can_be_switched_off() {
    let a = app(Page::Einstellungen, true);
    assert!(a.error_reports, "Standard: an");
    assert_eq!(a.fraw_url, "https://fraw.tstieh.de");
    let mut h = harness_sized(a, 5000.0);
    save(&mut h, "einstellungen-fraw");
    let _ = h.get_by_label("Anonyme Fehlerberichte senden an");
    let _ = h.get_by_label("fraw");
    let _ = h.get_by_label("Meldet Fehlerart, Programmschritt und Version");
    let url = h.get_all_by_role(egui::accesskit::Role::TextInput).last().unwrap();
    assert_eq!(url.value().as_deref(), Some("https://fraw.tstieh.de"));
    h.get_all_by_label("Aus").last().unwrap().click();
    h.run_steps(2);
    assert!(!h.state().error_reports);
}

const BERICHT: &str = r#"{"component":"engine","stage":"lesen","kind":"UnreadablePage","severity":"WARNUNG",
    "fingerprint":"engine.lesen.UnreadablePage","message":"Seite 3: ein Bild darin ist zu groß zum Lesen",
    "trace":["tacita/document.py:212 analyse"]}"#;

#[test]
fn error_line_under_engine_error() {
    let mut a = idle_app(true);
    a.feed(ev(&format!(r#"{{"event":"error","message":"Ein Bild im Dokument ist zu groß zum Lesen","bericht":{BERICHT}}}"#)), 0.0);
    let h = harness(a);
    let _ = h.get_by_label("Fehler Q9Z2-NTZ · noch nicht gemeldet");
}

#[test]
fn failed_document_shows_code_and_incident_once_reported() {
    use tacita_app::fraw::Outcome;
    let mut a = app(Page::Pruefliste, true);
    a.feed(ev(&format!(r#"{{"event":"doc_done","doc":"2025/Befund.pdf","status":"FEHLER",
        "reasons":["Ein Bild im Dokument ist zu groß zum Lesen"],"out":"","bericht":{BERICHT}}}"#)), 0.0);
    a.feed(ev(r#"{"event":"state","workspace":"/w","running":false,"inbox":1,"terms":[],"exceptions":[],"questions":[],
        "documents":[{"doc":"2025/Befund.pdf","out":"","status":"FEHLER","reasons":["Ein Bild im Dokument ist zu groß zum Lesen"]}],
        "options":{}}"#), 0.0);
    a.fehler.lock().unwrap().insert("2025/Befund.pdf".into(),
        Outcome::Reported { code: "K7QM-XRT".into(), incident: "7QK3M2-X4TD".into() });
    let mut h = harness(a);
    save(&mut h, "pruefliste-fehlercode");
    let _ = h.get_by_label("Fehler K7QM-XRT · Vorfall 7QK3M2-X4TD");
}

#[test]
fn no_error_code_when_reports_are_switched_off() {
    let mut a = idle_app(true);
    a.error_reports = false;
    a.feed(ev(&format!(r#"{{"event":"error","message":"Ein Bild im Dokument ist zu groß zum Lesen","bericht":{BERICHT}}}"#)), 0.0);
    let h = harness(a);
    assert!(h.query_by_label_contains("Q9Z2-NTZ").is_none());
}

#[test]
fn every_language_model_can_be_picked_and_auto_is_one_click_away() {
    let mut h = harness_sized(app(Page::Einstellungen, true), 4000.0);
    save(&mut h, "einstellungen-sprachmodelle");
    assert_eq!(h.get_all_by_label("Ausgewählt").count(), 1, "genau ein Modell ist gewählt");
    h.get_all_by_label("Verwenden").next().unwrap().click(); // die erste Zeile: Automatisch
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "sprachmodell.stufe"
        && c["value"] == "auto"), "{:?}", h.state().outbox);
    assert!(h.query_by_label("Nimmt das beste Modell für diese Grafikkarte, hier Gemma 4 26B (MoE)").is_some());
    h.get_by_label("Ein Modell").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "ki_zweitmodell"
        && c["value"] == ""), "{:?}", h.state().outbox);
}

#[test]
fn big_models_can_be_split_into_ram_on_request() {
    let mut a = app(Page::Einstellungen, true);
    a.model.state.options.insert("sprachmodell.auslagern".into(), serde_json::json!(false));
    let mut h = harness_sized(a, 4000.0);
    let _ = h.get_by_label("Große Modelle mit Arbeitsspeicher");
    let before = h.state().outbox.len();
    let count = h.query_all_by_label("An").count();
    for n in 0..count {
        h.query_all_by_label("An").nth(n).unwrap().click();
        h.run_steps(2);
        if h.state().outbox[before..].iter().any(|c| c["key"] == "sprachmodell.auslagern") {
            break;
        }
    }
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "sprachmodell.auslagern"
        && c["value"] == true), "{:?}", h.state().outbox);
}

#[test]
fn language_model_slider_shows_the_model_the_engine_uses() {
    // Eingestellt ist ein Modell, das laut Hardware nicht passt. Früher zeigte der Regler dann das erste passende,
    // der Download lud dieses, und die Engine suchte weiter das eingestellte.
    let mut a = app(Page::Einstellungen, true);
    a.model.state.options.insert("sprachmodell.stufe".into(), serde_json::json!("gemma4-31b"));
    let mut h = harness_sized(a, 4000.0);
    h.get_by_label("Gemma 4 31B herunterladen (17,7 GB)").click();
    h.run_steps(2);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "install_llm" && c["model"] == "gemma4-31b"),
            "{:?}", h.state().outbox);
}

#[test]
fn every_document_can_be_found_and_edited_not_only_the_unsure_ones() {
    let mut h = harness(app(Page::Pruefliste, true));
    assert!(h.query_all_by_label("Entlassbrief_KH.pdf").next().is_none(), "zuerst nur die zu prüfenden");
    h.get_by_label_contains("Alle  ").click();
    h.run_steps(2);
    assert!(h.query_all_by_label("Entlassbrief_KH.pdf").next().is_some());
    h.get_by_label("Dateiname suchen").click();
    h.run_steps(1);
    h.get_by_label("Dateiname suchen").type_text("entlass");
    h.run_steps(3);
    assert!(h.query_all_by_label("Labor_0412.pdf").next().is_none(), "Suche grenzt ein");
    h.get_all_by_label("Entlassbrief_KH.pdf").next().unwrap().click();
    h.run_steps(2);
    assert_eq!(h.state().page, Page::Bearbeiten);
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "doc_detail" && c["doc"] == "2023/Briefe/Entlassbrief_KH.pdf"));
}

#[test]
fn documents_load_thumbnails_only_for_what_is_visible_and_show_them() {
    let mut a = app(Page::Pruefliste, true);
    a.docs_all_for_test();
    let mut many = String::new();
    for i in 0..400 {
        many += &format!(r#"{{"doc":"stapel/brief_{i:03}.pdf","out":"stapel/brief_{i:03}","status":"OK","reasons":[]}},"#);
    }
    let state = format!(r#"{{"event":"state","workspace":"/w","running":false,"inbox":400,"persons":[],"terms":[],
        "exceptions":[],"suggestions":[],"questions":[],"documents":[{}],"options":{{}}}}"#, many.trim_end_matches(','));
    a.feed(ev(&state), 0.0);
    let mut h = harness(a);
    h.run_steps(2);
    let asked: Vec<String> = h.state().outbox.iter().filter(|c| c["cmd"] == "thumbs")
        .flat_map(|c| c["docs"].as_array().unwrap().iter().map(|d| d.as_str().unwrap().to_string())).collect();
    assert!(asked.contains(&"stapel/brief_000.pdf".to_string()));
    assert!(asked.len() < 100, "nur sichtbare Reihen plus Vorlauf, nicht alle 400: {}", asked.len());
    let items: Vec<serde_json::Value> = asked.iter().map(|d| serde_json::json!({"doc": d, "image": "preview.png", "pages": 2})).collect();
    h.state_mut().feed(serde_json::from_value(serde_json::json!({"event": "thumbs", "items": items})).unwrap(), 0.0);
    h.run_steps(3);
    save(&mut h, "dokumente-raster");
    h.run_steps(2);
    let again = h.state().outbox.iter().filter(|c| c["cmd"] == "thumbs").count();
    assert_eq!(again, 1, "schon angefragte werden nicht erneut angefragt");
}

#[test]
fn review_runs_document_after_document_with_one_key() {
    let mut a = app(Page::Pruefliste, true);
    a.feed(ev(r#"{"event":"done","summary":{"ok":1,"pruefen":2,"fehler":0}}"#), 0.0);
    let mut h = harness(a);
    h.get_by_label("Prüfen starten").click();
    h.run_steps(2);
    let first = h.state().outbox.iter().rev().find(|c| c["cmd"] == "doc_detail").unwrap()["doc"].as_str().unwrap().to_string();
    let detail = |doc: &str| serde_json::from_value::<tacita_app::model::Event>(serde_json::json!({"event": "doc_detail",
        "doc": doc, "pages": [{"page": 0, "image": "preview.png", "boxes": [], "words": [], "manuell": []}]})).unwrap();
    h.state_mut().feed(detail(&first), 0.0);
    h.run_steps(3);
    assert!(h.query_by_label("1 von 2").is_some());
    save(&mut h, "bearbeiten-reihe");
    key(&mut h, egui::Key::Enter, egui::Modifiers::COMMAND);
    let sent = &h.state().outbox;
    let set = sent.iter().rev().find(|c| c["cmd"] == "set_manual").expect("gespeichert");
    assert_eq!((set["doc"].as_str().unwrap(), set["geprueft"] == true, set["apply"] == true), (first.as_str(), true, true));
    let second = sent.iter().rev().find(|c| c["cmd"] == "doc_detail").unwrap()["doc"].as_str().unwrap().to_string();
    assert_ne!(first, second, "öffnet sofort das nächste");
    h.state_mut().feed(detail(&second), 0.0);
    h.run_steps(3);
    assert!(h.query_by_label("2 von 2").is_some());
    h.get_by_label("Fertig").click();
    h.run_steps(2);
    assert_eq!(h.state().page, Page::Pruefliste);
    assert!(h.query_by_label("Alle Dokumente der Reihe sind durchgesehen.").is_some());
}

#[test]
fn opening_another_document_saves_the_changed_one_first() {
    let mut h = editor_harness();
    h.state_mut().model.editor.as_mut().unwrap().add_box(0, [0.2, 0.8, 0.4, 0.85]);
    h.run_steps(2);
    h.get_by_label("← Dokumente").click();
    h.run_steps(2);
    h.get_all_by_label("IMG_2231.jpg").next().unwrap().click();
    h.run_steps(2);
    let set = h.state().outbox.iter().find(|c| c["cmd"] == "set_manual").expect("still gespeichert");
    assert_eq!(set["doc"], "2025/Befunde/Labor_0412.pdf");
    assert_eq!(set["hinzu"].as_array().unwrap().len(), 1);
    assert_eq!(set["apply"], true);
}

#[test]
fn settings_say_that_metadata_is_always_removed() {
    let h = harness_sized(app(Page::Einstellungen, true), 2800.0);
    assert!(h.query_by_label("Immer entfernt").is_some());
}

#[test]
fn synced_folders_are_recognised() {
    use tacita_app::app::sync_service;
    use std::path::Path;
    assert_eq!(sync_service(Path::new(r"C:\Users\Hans\OneDrive\Dokumente\Tacita")), Some("OneDrive"));
    assert_eq!(sync_service(Path::new(r"C:\Users\Hans\OneDrive - Praxis Müller\Tacita")), Some("OneDrive"));
    assert_eq!(sync_service(Path::new("/home/hans/Dropbox/Tacita")), Some("Dropbox"));
    assert_eq!(sync_service(Path::new(r"G:\Meine Ablage\Tacita")), Some("Google Drive"));
    assert_eq!(sync_service(Path::new(r"C:\Users\Hans\iCloudDrive\Tacita")), Some("iCloud"));
    assert_eq!(sync_service(Path::new(r"C:\Users\Hans\Documents\Tacita")), None);
    assert_eq!(sync_service(Path::new("/home/tom/Dokumente/Tacita")), None);
}

#[test]
fn a_workspace_in_onedrive_gets_a_warning_until_it_is_acknowledged() {
    let mut a = TacitaApp::detached(PathBuf::from(r"C:\Users\Hans\OneDrive\Dokumente\Tacita"), false);
    a.feed(ev(r#"{"event":"ready","version":"0.1.0"}"#), 0.0);
    let mut h = harness(a);
    h.get_by_label_contains("liegt in OneDrive");
    save(&mut h, "onedrive");
    h.get_by_label("Verstanden").click();
    h.run_steps(3);
    assert!(h.query_by_label_contains("liegt in OneDrive").is_none());
    h.state_mut().page = Page::Einstellungen;
    h.run_steps(3);
    h.get_by_label_contains("liegt in OneDrive");
}

fn scratch(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("tacita-einlegen-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

#[test]
fn dropped_files_are_copied_into_the_inbox() {
    use tacita_app::einlegen::import;
    let root = scratch("kopie");
    let (src, eingang) = (root.join("Downloads"), root.join("Tacita/Eingang"));
    std::fs::create_dir_all(src.join("Akte Mai/Labor")).unwrap();
    std::fs::write(src.join("Brief.pdf"), b"%PDF-1 eins").unwrap();
    std::fs::write(src.join("Notiz.xyz"), b"x").unwrap();
    std::fs::write(src.join("Akte Mai/Befund.PDF"), b"%PDF-1 zwei").unwrap();
    std::fs::write(src.join("Akte Mai/Labor/Werte.png"), b"png").unwrap();
    std::fs::write(src.join("Akte Mai/.DS_Store"), b"").unwrap();
    let formats: Vec<String> = [".pdf", ".png"].iter().map(|s| s.to_string()).collect();
    let r = import(&eingang, &[src.join("Brief.pdf"), src.join("Notiz.xyz"), src.join("Akte Mai")], &formats);
    assert_eq!(r.copied, 3, "{r:?}");
    assert_eq!(r.skipped, vec!["Notiz.xyz".to_string()]);
    assert!(eingang.join("Brief.pdf").exists() && eingang.join("Akte Mai/Labor/Werte.png").exists());
    assert!(eingang.join("Akte Mai/Befund.PDF").exists() && !eingang.join("Akte Mai/.DS_Store").exists());
    assert!(src.join("Brief.pdf").exists(), "Originale bleiben, wo sie sind");
    // dieselbe Datei noch einmal: kein Doppel; gleicher Name, anderer Inhalt: eigener Name
    let r = import(&eingang, &[src.join("Brief.pdf")], &formats);
    assert_eq!((r.copied, r.already), (0, 1));
    std::fs::write(src.join("Brief.pdf"), b"%PDF-1 anders").unwrap();
    let r = import(&eingang, &[src.join("Brief.pdf")], &formats);
    assert_eq!(r.copied, 1);
    assert_eq!(std::fs::read(eingang.join("Brief (2).pdf")).unwrap(), b"%PDF-1 anders");
    let leftovers: Vec<_> = std::fs::read_dir(&eingang).unwrap().flatten()
        .filter(|e| e.file_name().to_string_lossy().ends_with(".part")).collect();
    assert!(leftovers.is_empty(), "keine halben Kopien");
    std::fs::remove_dir_all(&root).unwrap();
}

#[derive(Debug)]
struct Dropped(PathBuf);

impl egui::DroppedFile for Dropped {
    fn path(&self) -> &std::path::Path {
        &self.0
    }
    fn bytes(&self) -> Result<Vec<u8>, String> {
        std::fs::read(&self.0).map_err(|e| e.to_string())
    }
}

#[test]
fn dropping_files_on_the_window_puts_them_into_the_inbox() {
    let root = scratch("fenster");
    std::fs::write(root.join("Arztbrief.pdf"), b"%PDF-1").unwrap();
    std::fs::write(root.join("Foto.heif-unbekannt"), b"x").unwrap();
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    a.feed(ev(r#"{"event":"ready","version":"0.1.0","formats":[".pdf",".png"]}"#), 0.0);
    let mut h = harness(a);
    h.input_mut().hovered_files.push(egui::HoveredFile { path: Some(root.join("Arztbrief.pdf")), mime: String::new() });
    h.run_steps(2);
    h.get_by_label_contains("in den Eingang zu legen");
    save(&mut h, "ablegen");
    h.input_mut().hovered_files.clear();
    for f in ["Arztbrief.pdf", "Foto.heif-unbekannt"] {
        h.input_mut().dropped_files.push(std::sync::Arc::new(Dropped(root.join(f))));
    }
    for _ in 0..40 {
        h.run_steps(1);
        if h.query_by_label_contains("im Eingang").is_some() {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
    h.get_by_label_contains("1 Datei liegt jetzt im Eingang");
    h.get_by_label_contains(".heif-unbekannt");
    save(&mut h, "abgelegt");
    assert!(root.join("Tacita/Eingang/Arztbrief.pdf").exists());
    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn the_inbox_folder_opens_from_every_page() {
    let root = scratch("oeffnen");
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    a.page = Page::Begriffe;
    let mut h = harness(a);
    h.get_by_label("Eingang öffnen").click();
    h.run_steps(2);
    let eingang = root.join("Tacita/Eingang");
    assert!(eingang.is_dir(), "fehlt der Ordner, wird er angelegt");
    assert_eq!(h.state().opened.as_deref(), Some(eingang.as_path()));
    std::fs::remove_dir_all(&root).unwrap();
}

fn wait_for(h: &mut Harness<'static, TacitaApp>, text: &str) {
    for _ in 0..80 {
        h.run_steps(1);
        if h.query_by_label_contains(text).is_some() {
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
    panic!("»{text}« erscheint nicht");
}

#[test]
fn a_screenshot_pasted_with_ctrl_v_lands_in_the_inbox() {
    let root = scratch("bildschirmfoto");
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    a.feed(ev(r#"{"event":"ready","version":"0.1.0","formats":[".pdf",".png"]}"#), 0.0);
    let mut h = harness(a);
    let shot = egui::ColorImage::new([40, 30], vec![egui::Color32::from_rgb(200, 30, 30); 1200]);
    h.event(egui::Event::PasteImage(std::sync::Arc::new(shot.clone())));
    wait_for(&mut h, "im Eingang");
    h.get_by_label_contains("Bildschirmfoto.png");
    save(&mut h, "eingefuegt");
    let img = image::open(root.join("Tacita/Eingang/Bildschirmfoto.png")).unwrap();
    assert_eq!((img.width(), img.height()), (40, 30));
    // dasselbe Bild noch einmal: kein Doppel
    h.event(egui::Event::PasteImage(std::sync::Arc::new(shot)));
    wait_for(&mut h, "lag schon dort");
    let files: Vec<_> = std::fs::read_dir(root.join("Tacita/Eingang")).unwrap().flatten().collect();
    assert_eq!(files.len(), 1, "keine Reste und kein Doppel");
    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn text_pasted_into_a_text_field_is_not_imported() {
    let root = scratch("textfeld");
    std::fs::write(root.join("Brief.pdf"), b"%PDF-1").unwrap();
    let mut a = app(Page::Begriffe, true);
    a.workspace = root.join("Tacita");
    let mut h = harness(a);
    h.get_all_by_role(egui::accesskit::Role::TextInput).next().unwrap().focus();
    h.run_steps(2);
    h.event(egui::Event::Paste(root.join("Brief.pdf").display().to_string()));
    h.run_steps(6);
    assert!(!root.join("Tacita/Eingang/Brief.pdf").exists(), "der Pfad gehört ins Textfeld");
    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn file_paths_pasted_as_text_are_imported() {
    let root = scratch("pfade");
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    std::fs::create_dir_all(&root).unwrap();
    std::fs::write(root.join("Brief.pdf"), b"%PDF-1").unwrap();
    a.feed(ev(r#"{"event":"ready","version":"0.1.0","formats":[".pdf"]}"#), 0.0);
    let mut h = harness(a);
    // ein Dateipfad als Text, ohne Textfeld im Fokus: wie im Dateimanager kopiert
    h.event(egui::Event::Paste(format!("file://{}", root.join("Brief.pdf").display())));
    wait_for(&mut h, "im Eingang");
    assert!(root.join("Tacita/Eingang/Brief.pdf").exists());
    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn files_copied_in_the_explorer_are_pasted_with_the_button() {
    let root = scratch("einfuegen");
    std::fs::write(root.join("Befund.pdf"), b"%PDF-1").unwrap();
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    let file = root.join("Befund.pdf");
    a.clipboard = std::sync::Arc::new(move || tacita_app::einlegen::Clip::Files(vec![file.clone()]));
    a.feed(ev(r#"{"event":"ready","version":"0.1.0","formats":[".pdf"]}"#), 0.0);
    let mut h = harness(a);
    h.get_by_label("Einfügen").click();
    wait_for(&mut h, "im Eingang");
    assert!(root.join("Tacita/Eingang/Befund.pdf").exists());
    let mut a = TacitaApp::detached(root.join("Tacita"), false);
    a.clipboard = std::sync::Arc::new(|| tacita_app::einlegen::Clip::Nothing);
    let mut h = harness(a);
    h.get_by_label("Einfügen").click();
    wait_for(&mut h, "kein Bild und keine Datei");
    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn every_page_shows_the_progress_of_a_run() {
    for page in [Page::Fragen, Page::Begriffe, Page::Pruefliste, Page::Einstellungen] {
        let mut a = running_app();
        a.page = page;
        let h = harness(a);
        assert!(h.query_by_label_contains("Lesen und Texterkennung · 12 von 61").is_some(), "{page:?}");
    }
    // Parallel: die langsamste Phase bestimmt die Anzeige
    let mut a = running_app();
    a.feed(ev(r#"{"event":"phase","name":"ki","total":61}"#), 0.0);
    a.feed(ev(r#"{"event":"progress","phase":"ki","done":5,"total":61,"doc":"a.pdf"}"#), 0.0);
    a.page = Page::Begriffe;
    let mut h = harness(a);
    h.get_by_label_contains("KI-Erkennung · 5 von 61");
    save(&mut h, "fortschritt-begriffe");
}

fn experimentell(aktiv: bool) -> TacitaApp {
    let mut a = app(Page::Einstellungen, true);
    a.open_sections.insert("experimentell".into());
    for (k, v) in [("experimentell.aktiv", aktiv), ("experimentell.seitenbild", true), ("experimentell.konsens", true),
                   ("experimentell.angriff", false), ("experimentell.entwurf", false),
                   ("experimentell.unsicherheit", false), ("experimentell.fein_auslagern", false)] {
        a.model.state.options.insert(k.into(), serde_json::json!(v));
    }
    a.model.hardware.as_mut().unwrap().insert("zusatz".into(), serde_json::json!({
        "modell": "gemma4-26b", "sehen": {"key": "sehen:gemma4-26b", "gb": 1.2, "da": false}, "entwurf": null,
        "zweites": {"id": "qwen3-8b", "name": "Qwen3 8B", "gb": 5.0, "installiert": false}}));
    a
}

#[test]
fn experimental_features_hide_behind_one_switch() {
    let h = harness_sized(experimentell(false), 5000.0);
    let _ = h.get_by_label("Experimentelle Funktionen aktivieren");
    assert!(h.query_by_label("Angriff auf die Schwärzung").is_none(), "einzelne Funktionen erst nach dem Hauptschalter");
    let mut h = harness_sized(experimentell(true), 5000.0);
    for title in ["Angriff auf die Schwärzung", "Seitenbild ansehen", "Zweites Sprachmodell", "Entwurfsmodell",
                  "Zögern zeigen", "Feines Auslagern"] {
        let _ = h.get_by_label(title);
    }
    let before = h.state().outbox.len();
    let count = h.query_all_by_label("An").count();
    for n in 0..count {
        h.query_all_by_label("An").nth(n).unwrap().click();
        h.run_steps(2);
        if h.state().outbox[before..].iter().any(|c| c["key"] == "experimentell.angriff") {
            break;
        }
    }
    assert!(h.state().outbox.iter().any(|c| c["cmd"] == "set_option" && c["key"] == "experimentell.angriff"
        && c["value"] == true), "{:?}", h.state().outbox);
}

#[test]
fn experimental_extras_can_be_downloaded() {
    let mut h = harness_sized(experimentell(true), 5000.0);
    h.get_by_label("Bild-Projektor herunterladen (1,2 GB)").click();
    h.run_steps(2);
    h.get_all_by_label("Qwen3 8B herunterladen (5,0 GB)").last().unwrap().click();
    h.run_steps(2);
    let sent: Vec<_> = h.state().outbox.iter().filter(|c| c["cmd"] == "install_llm").map(|c| c["model"].clone()).collect();
    assert_eq!(sent, vec![serde_json::json!("sehen:gemma4-26b"), serde_json::json!("qwen3-8b")]);
}
