//! Signed compiler outputs for the installed Java HTTP fixture.
use super::http_custody::CurrentHttpInput;
use super::reconstructed_http::SelectedHttpCustody;
use super::{digest, Profile};
use latent_core::PlatformError;

#[cfg(test)]
mod tests;

pub(super) const MARKER: &str = "6af24ed58b8988a5f01537aa0cb2a01df238b6e24c204f5ba41cca43e4ecb8e2";
const REQUIREMENTS: &str = "d2375f690450ea3d01a5db7117636341aebbb491cb845bdb504d2263c468946d";
const WRITER_REQUIREMENTS: &str =
    "ce3253218187905eca59c9db04eb7fc22493d33fdf5570214e7f1b790cd6cff4";

const COMPONENTS: [(&str, Profile); 5] = [
    (
        "sha256:1348a863c65897f9f93112417f2a4bd1d25b6bd9582a50dd667773ddb61137e8",
        Profile::CurrentLegacy,
    ),
    (
        "sha256:49057c5bccbead449e137a1908197ab14563b4f70e17656f995ccc993b17deb0",
        Profile::CurrentCompatible,
    ),
    (
        "sha256:a31b92bcdc00938589380c497c0bd80351872aab2d2a57e103cee8c689d2864f",
        Profile::CurrentWriter,
    ),
    (
        "sha256:874c2671a0058a19307310b45457d4022b162cf556479459fa252b3673408fe4",
        Profile::CurrentDiagnostic,
    ),
    (
        "sha256:85606d5ea0ac273dd95980e502f787877067a2652750b2c032b29d67179c42c0",
        Profile::CurrentValues,
    ),
];

pub(super) fn profile(component: &str) -> Option<Profile> {
    COMPONENTS
        .iter()
        .find_map(|&(id, profile)| (id == component).then_some(profile))
}

pub(super) fn select(
    expected: Profile,
    input: &CurrentHttpInput<'_>,
) -> Result<SelectedHttpCustody, PlatformError> {
    let (companion, requirements) = if expected == Profile::CurrentWriter {
        (
            "sha256:e5719a610fb20811a402aed0531d13d71547978104048d9e275ae7b7ae061c49",
            WRITER_REQUIREMENTS,
        )
    } else {
        (
            "sha256:24a689c7166ffbdbaacefa8d7d7efe18a98d532adc94fc4392968aaab837349d",
            REQUIREMENTS,
        )
    };
    if profile(input.component) != Some(expected)
        || input.companion != companion
        || input.requirements_digest != format!("sha256:{requirements}")
        || digest(input.requirements) != requirements
        || digest(input.marker) != MARKER
    {
        return Err(super::super::denied());
    }
    Ok(SelectedHttpCustody::Installed)
}
