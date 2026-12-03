//! Remap function-indexed names in public and frozen derived cores.
//!
//! Root wrapping moves original bodies to appended indices. The frozen Rust
//! derivations retain the original name-row order, which is no longer monotonic
//! after that remap. Do not sort those rows: their bytes are part of the complete
//! source proof. The public transform emits strictly increasing indices.
use wasm_encoder::{
    IndirectNameMap, NameMap, NameSection,
    reencode::{self, Reencode},
};
use wasmparser::Name;

type Error = reencode::Error<&'static str>;

fn seen(functions: u32) -> Result<Vec<bool>, Error> {
    if functions > super::MAX_FUNCTIONS {
        return Err(Error::UserError("rust-derived-name-function-bound"));
    }
    let mut seen = Vec::new();
    seen.try_reserve_exact(functions as usize)
        .map_err(|_| Error::UserError("rust-derived-name-allocation"))?;
    seen.resize(functions as usize, false);
    Ok(seen)
}

fn claim(seen: &mut [bool], index: u32) -> Result<(), Error> {
    let entry = seen
        .get_mut(index as usize)
        .ok_or(Error::UserError("rust-derived-name-function-bound"))?;
    if std::mem::replace(entry, true) {
        return Err(Error::UserError("rust-derived-name-duplicate"));
    }
    Ok(())
}

pub(super) fn subsection(
    rewrite: &mut super::RewriteAdmission,
    output: &mut NameSection,
    name: Name<'_>,
) -> Result<(), Error> {
    match name {
        Name::Function(map) => {
            let mut seen = seen(rewrite.plan.function)?;
            let mut names = NameMap::new();
            // Use the raw, syntax-checked rows only here. The original function
            // domain and uniqueness remain bounded; only row order is retained.
            for row in map.names {
                let row = row?;
                claim(&mut seen, row.index)?;
                names.append(rewrite.function_index(row.index)?, row.name);
            }
            output.functions(&names);
        }
        Name::Local(map) => {
            output.locals(&indirect(rewrite, map)?);
        }
        Name::Label(map) => {
            output.labels(&indirect(rewrite, map)?);
        }
        other => reencode::utils::parse_custom_name_subsection(rewrite, output, other)?,
    }
    Ok(())
}

fn indirect(
    rewrite: &mut super::RewriteAdmission,
    map: wasmparser::IndirectNameMap<'_>,
) -> Result<IndirectNameMap, Error> {
    let mut seen = seen(rewrite.plan.function)?;
    let mut names = IndirectNameMap::new();
    for row in map.names {
        let row = row?;
        claim(&mut seen, row.index)?;
        // Inner local/label indices are never remapped. Keep the current
        // parser's ordering, duplicate and encoding checks for these maps.
        let inner = reencode::utils::name_map(row.names, Ok)?;
        names.append(rewrite.function_index(row.index)?, &inner);
    }
    Ok(names)
}

// Admission appends one wrapper. Root wrapping appends up to three bodies.
// Retain only the relocated rows and emit those in their new index order.
fn ordered<T, R: Reencode<Error = &'static str>>(
    rewrite: &mut R,
    original_functions: u32,
    rows: impl Iterator<Item = Result<(u32, T), Error>>,
    mut append: impl FnMut(u32, T),
) -> Result<(), Error> {
    let mut moved = [None, None, None];
    for row in rows {
        let (index, value) = row?;
        if index >= original_functions {
            return Err(Error::UserError("rust-derived-name-function-bound"));
        }
        let mapped = rewrite.function_index(index)?;
        if let Some(offset) = mapped.checked_sub(original_functions) {
            let slot = moved
                .get_mut(offset as usize)
                .ok_or(Error::UserError("rust-derived-name-function-bound"))?;
            if slot.replace((mapped, value)).is_some() {
                return Err(Error::UserError("rust-derived-name-duplicate"));
            }
        } else {
            append(mapped, value);
        }
    }
    for (index, value) in moved.into_iter().flatten() {
        append(index, value);
    }
    Ok(())
}

pub(crate) fn ordered_subsection<R: Reencode<Error = &'static str>>(
    rewrite: &mut R,
    original_functions: u32,
    output: &mut NameSection,
    section: Name<'_>,
) -> Result<(), Error> {
    let labels = matches!(section, Name::Label(_));
    match section {
        Name::Function(map) => {
            let mut names = NameMap::new();
            let rows = map.into_iter().map(|row| {
                let row = row?;
                Ok((row.index, row.name))
            });
            ordered(rewrite, original_functions, rows, |index, name| {
                names.append(index, name)
            })?;
            output.functions(&names);
        }
        Name::Local(map) | Name::Label(map) => {
            let mut names = IndirectNameMap::new();
            let rows = map.into_iter().map(|row| {
                let row = row?;
                Ok((row.index, reencode::utils::name_map(row.names, Ok)?))
            });
            ordered(rewrite, original_functions, rows, |index, inner| {
                names.append(index, &inner)
            })?;
            if labels {
                output.labels(&names);
            } else {
                output.locals(&names);
            }
        }
        other => reencode::utils::parse_custom_name_subsection(rewrite, output, other)?,
    }
    Ok(())
}
