use super::*;
use serde_json::Value;

#[test]
fn accepts_only_paired_installed_inputs() {
    let packet: Value = serde_json::from_slice(include_bytes!(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../tools/fixtures/java-transaction/installed-http.json"
    )))
    .unwrap();
    let marker = include_bytes!("../fixtures/http-marker-installed.json");
    let ordinary = include_bytes!("../fixtures/http-requirements-installed.json");
    let writer = include_bytes!("../fixtures/http-writer-requirements-installed.json");
    for (name, expected) in [
        ("put-once-legacy-v1", Profile::CurrentLegacy),
        ("put-once-compatible-v2", Profile::CurrentCompatible),
        ("put-once-writer-v2", Profile::CurrentWriter),
        ("put-once-diagnostics", Profile::CurrentDiagnostic),
        ("put-once-values", Profile::CurrentValues),
    ] {
        let materials = &packet["captures"]["variants"][name]["materials"];
        let id = |kind: &str| materials[kind]["sha256"].as_str().unwrap();
        let (requirements, other): (&[u8], &[u8]) = if expected == Profile::CurrentWriter {
            (writer, ordinary)
        } else {
            (ordinary, writer)
        };
        let input = CurrentHttpInput {
            component: id("component"),
            companion: id("companion"),
            marker,
            requirements_digest: id("requirements"),
            requirements,
        };
        assert_eq!(Profile::installed(input.component).unwrap(), expected);
        assert_eq!(
            id("currentHttpMarker"),
            format!("sha256:{}", digest(marker))
        );
        assert_eq!(
            SelectedHttpCustody::select(expected, &input).unwrap(),
            SelectedHttpCustody::Installed
        );
        for changed in [
            CurrentHttpInput {
                component: "sha256:unknown",
                ..input
            },
            CurrentHttpInput {
                companion: "sha256:other",
                ..input
            },
            CurrentHttpInput {
                marker: include_bytes!("../fixtures/http-marker-original.json"),
                ..input
            },
            CurrentHttpInput {
                requirements: other,
                ..input
            },
            CurrentHttpInput {
                requirements_digest: "sha256:other",
                ..input
            },
        ] {
            assert!(SelectedHttpCustody::select(expected, &changed).is_err());
        }
        let other_profile = if expected == Profile::CurrentWriter {
            Profile::CurrentLegacy
        } else {
            Profile::CurrentWriter
        };
        assert!(SelectedHttpCustody::select(other_profile, &input).is_err());
    }
}
