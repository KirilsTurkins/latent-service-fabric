//! Pinned development fixture for the installed HTTP recovery exercises.
use std::{ffi::OsString, path::Path};

use super::{sign_selected, Result, NAMES};

const SOURCE: &str = "72078151e2129962ddb26725d93668a928c1fbb8";
const PROFILE: &str =
    "qualified-http-v1:06ebbd52091425f1bf868cf2b375b96d67d51ef5f154fba1401f0635cd52155b";
const PINS: &[u8] = include_bytes!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../tools/fixtures/java-transaction/installed-http.json"
));

pub(crate) fn sign_installed_java(args: &[OsString]) -> Result<()> {
    let names: &[&str] = match args.first().and_then(|mode| mode.to_str()) {
        Some("fixture-sign-installed-java-schema") => &NAMES,
        Some("fixture-sign-installed-java-values") => &["put-once-values"],
        Some("fixture-sign-installed-java-poststage") => &["put-once-poststage-http-denial"],
        _ => return Err("unrecognized installed Java fixture".into()),
    };
    let [_, output, source, paths @ ..] = args else {
        return Err("expected output, compiler source and selected inputs".into());
    };
    sign_selected(
        Path::new(output),
        source.to_str().ok_or("expected compiler source")?,
        paths,
        names,
        PINS,
        PROFILE,
        SOURCE,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn exact_source_and_recipient_cover_distinct_positive_and_negative_controls() {
        let packet: Value = serde_json::from_slice(PINS).unwrap();
        let captures = &packet["captures"];
        assert_eq!(captures["sourceCommit"], SOURCE);
        assert_eq!(captures["nativeIdempotencyProfile"], PROFILE);
        let variants = captures["variants"].as_object().unwrap();
        let mut digests = std::collections::BTreeSet::new();
        for name in NAMES.into_iter().chain([
            "forbidden-http",
            "put-once-values",
            "put-once-poststage-http-denial",
        ]) {
            let material = &variants[name]["materials"];
            assert!(digests.insert(material["component"]["sha256"].as_str().unwrap()));
            assert_eq!(
                material.get("currentHttpMarker").is_some(),
                name.starts_with("put-once-")
            );
        }
        assert_eq!(digests.len(), variants.len());
    }

    #[test]
    fn fixture_refuses_wrong_source_partial_or_unknown_selection_before_reading_any_package() {
        let mut args = vec![
            OsString::from("fixture-sign-installed-java-schema"),
            OsString::from("unselected"),
            OsString::from(SOURCE),
            OsString::from("partial"),
        ];
        assert!(sign_installed_java(&args).is_err());
        args[0] = "fixture-sign-installed-java-values".into();
        args[2] = "unselected".into();
        assert!(sign_installed_java(&args).is_err());
        args[0] = "fixture-sign-installed-java-other".into();
        assert!(sign_installed_java(&args).is_err());
    }
}
