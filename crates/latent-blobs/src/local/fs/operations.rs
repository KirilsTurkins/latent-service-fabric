use super::{errno, Directory, Result};
use rustix::fs;

impl Directory {
    /// Replace one verified private regular sidecar atomically. Its caller must
    /// sync this directory and retain uncertainty if that durability fence fails.
    pub(crate) fn replace(&self, source: &str, target: &str, maximum: u64) -> Result<()> {
        let source_file = self.open_file(source, false, false, maximum)?;
        if self.present(target)? {
            self.open_file(target, false, false, maximum)?;
        }
        self.file_matches(source, &source_file, maximum)?;
        fs::renameat(&self.file, source, &self.file, target).map_err(errno)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};

    fn temporary_root() -> tempfile::TempDir {
        tempfile::Builder::new()
            .permissions(std::fs::Permissions::from_mode(0o700))
            .tempdir()
            .unwrap()
    }

    #[test]
    fn verified_sidecar_publication_preserves_create_and_replace_recovery() {
        for existing in [false, true] {
            let temp = temporary_root();
            let root = Directory::root(temp.path(), false).unwrap();
            root.write_new("pending", b"new").unwrap();
            if existing {
                root.write_new("record", b"old").unwrap();
            }
            root.replace("pending", "record", 3).unwrap();
            root.sync().unwrap();
            drop(root);
            let reopened = Directory::root(temp.path(), false).unwrap();
            assert!(!reopened.present("pending").unwrap());
            assert_eq!(reopened.small("record", 3).unwrap(), b"new");
        }
    }

    #[test]
    fn sidecar_replacement_refuses_unverified_source_and_destination() {
        for name in ["pending", "record"] {
            for invalid in ["symlink", "hardlink", "public", "oversized"] {
                let temp = temporary_root();
                let root = Directory::root(temp.path(), false).unwrap();
                root.write_new("pending", b"new").unwrap();
                root.write_new("record", b"old").unwrap();
                let path = temp.path().join(name);
                match invalid {
                    "symlink" => {
                        root.write_new("other", b"safe").unwrap();
                        std::fs::remove_file(&path).unwrap();
                        symlink("other", &path).unwrap();
                    }
                    "hardlink" => std::fs::hard_link(&path, temp.path().join("alias")).unwrap(),
                    "public" => {
                        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644))
                            .unwrap();
                    }
                    "oversized" => std::fs::write(&path, b"oversized").unwrap(),
                    _ => unreachable!(),
                }
                let source = std::fs::read(temp.path().join("pending")).unwrap();
                let target = std::fs::read(temp.path().join("record")).unwrap();
                assert!(
                    root.replace("pending", "record", 4).is_err(),
                    "{name}: {invalid}"
                );
                assert_eq!(std::fs::read(temp.path().join("pending")).unwrap(), source);
                assert_eq!(std::fs::read(temp.path().join("record")).unwrap(), target);
            }
        }
    }
}
