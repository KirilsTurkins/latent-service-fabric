use super::{incompatible, Comparison};
use latent_core::PlatformError;
use wit_parser::{Handle, Resolve, Type, TypeDefKind, TypeId, TypeOwner};

impl Comparison<'_> {
    pub(super) fn ty(
        &mut self,
        left: Type,
        right: Type,
        depth: usize,
    ) -> Result<(), PlatformError> {
        self.node(depth)?;
        // Aliases are transparent, but interface type names and named projection
        // references are checked separately; complete nested structure remains authoritative.
        if let Type::Id(id) = left {
            if let TypeDefKind::Type(inner) = self.left.types[id].kind {
                return self.ty(inner, right, depth + 1);
            }
        }
        if let Type::Id(id) = right {
            if let TypeDefKind::Type(inner) = self.right.types[id].kind {
                return self.ty(left, inner, depth + 1);
            }
        }
        match (left, right) {
            (Type::Id(left_id), Type::Id(right_id)) => {
                let left = &self.left.types[left_id].kind;
                let right = &self.right.types[right_id].kind;
                match (left, right) {
                    (TypeDefKind::Record(a), TypeDefKind::Record(b))
                        if a.fields.len() == b.fields.len() =>
                    {
                        self.width(a.fields.len())?;
                        for (a, b) in a.fields.iter().zip(&b.fields) {
                            if a.name != b.name {
                                return Err(incompatible("component-record-field-mismatch"));
                            }
                            self.ty(a.ty, b.ty, depth + 1)?;
                        }
                    }
                    (TypeDefKind::Variant(a), TypeDefKind::Variant(b))
                        if a.cases.len() == b.cases.len() =>
                    {
                        self.width(a.cases.len())?;
                        for (a, b) in a.cases.iter().zip(&b.cases) {
                            if a.name != b.name {
                                return Err(incompatible("component-variant-case-mismatch"));
                            }
                            self.optional(a.ty, b.ty, depth + 1)?;
                        }
                    }
                    (TypeDefKind::Flags(a), TypeDefKind::Flags(b))
                        if self.resources.contains(&"connect-attempt") =>
                    {
                        let owner = resource_identity(self.left, left_id)?;
                        if owner.0 != "latent:network-nonblocking/streams@0.2.0"
                            || !matches!(owner.1, "interest" | "events")
                            || resource_identity(self.right, right_id)? != owner
                            || !a
                                .flags
                                .iter()
                                .map(|f| &f.name)
                                .eq(b.flags.iter().map(|f| &f.name))
                        {
                            return Err(incompatible("component-stream-flags-mismatch"));
                        }
                        self.width(a.flags.len())?;
                    }
                    (TypeDefKind::Enum(a), TypeDefKind::Enum(b))
                        if a.cases.len() == b.cases.len() =>
                    {
                        self.width(a.cases.len())?;
                        if !a
                            .cases
                            .iter()
                            .map(|c| &c.name)
                            .eq(b.cases.iter().map(|c| &c.name))
                        {
                            return Err(incompatible("component-enum-case-mismatch"));
                        }
                    }
                    (TypeDefKind::Tuple(a), TypeDefKind::Tuple(b))
                        if a.types.len() == b.types.len() =>
                    {
                        self.width(a.types.len())?;
                        for (a, b) in a.types.iter().zip(&b.types) {
                            self.ty(*a, *b, depth + 1)?;
                        }
                    }
                    (TypeDefKind::Option(a), TypeDefKind::Option(b))
                    | (TypeDefKind::List(a), TypeDefKind::List(b)) => self.ty(*a, *b, depth + 1)?,
                    (TypeDefKind::Result(a), TypeDefKind::Result(b)) => {
                        self.optional(a.ok, b.ok, depth + 1)?;
                        self.optional(a.err, b.err, depth + 1)?;
                    }
                    (TypeDefKind::Resource, TypeDefKind::Resource) => {
                        let expected = resource_identity(self.left, left_id)?;
                        let actual = resource_identity(self.right, right_id)?;
                        if self.resources.is_empty()
                            || expected != actual
                            || crate::semantics::host::specification(&expected.0).is_none_or(
                                |profile| !profile.resource_types().contains(&expected.1),
                            )
                            || !self.resources.contains(&expected.1)
                        {
                            return Err(incompatible("unsupported-resource-identity"));
                        }
                    }
                    (TypeDefKind::Handle(Handle::Own(a)), TypeDefKind::Handle(Handle::Own(b)))
                    | (
                        TypeDefKind::Handle(Handle::Borrow(a)),
                        TypeDefKind::Handle(Handle::Borrow(b)),
                    ) => {
                        self.ty(Type::Id(*a), Type::Id(*b), depth + 1)?;
                    }
                    // Reject ownership substitutions, flags, maps, fixed lists,
                    // implicit future/stream and unresolved unknown types.
                    _ => return Err(incompatible("unsupported-or-mismatched-component-type")),
                }
            }
            (Type::ErrorContext, _) | (_, Type::ErrorContext) => {
                return Err(incompatible("unsupported-component-type"))
            }
            (a, b) if a == b => (),
            _ => return Err(incompatible("component-value-type-mismatch")),
        }
        Ok(())
    }

    pub(super) fn optional(
        &mut self,
        left: Option<Type>,
        right: Option<Type>,
        depth: usize,
    ) -> Result<(), PlatformError> {
        match (left, right) {
            (Some(a), Some(b)) => self.ty(a, b, depth),
            (None, None) => Ok(()),
            _ => Err(incompatible("component-optional-type-mismatch")),
        }
    }

    fn width(&self, size: usize) -> Result<(), PlatformError> {
        if size > self.limits.max_type_members {
            return Err(super::exhausted("component-type-member-limit"));
        }
        Ok(())
    }
}

fn resource_identity(resolve: &Resolve, id: TypeId) -> Result<(String, &str), PlatformError> {
    let resource = &resolve.types[id];
    let TypeOwner::Interface(interface) = resource.owner else {
        return Err(incompatible("unowned-resource-type"));
    };
    let name = resource
        .name
        .as_deref()
        .ok_or_else(|| incompatible("unnamed-resource-type"))?;
    let interface = resolve
        .id_of(interface)
        .ok_or_else(|| incompatible("unnamed-resource-interface"))?;
    Ok((interface, name))
}
