use super::{errno, name_valid, Directory, Identity, Result};
use rustix::fs::{self, RenameFlags};

impl Identity {
    pub fn hash_into(&self, hash: &mut impl sha2::Digest) {
        hash.update(self.device.to_le_bytes());
        hash.update(self.inode.to_le_bytes());
        hash.update(self.size.to_le_bytes());
        hash.update(self.modified.0.to_le_bytes());
        hash.update(self.modified.1.to_le_bytes());
        hash.update(self.changed.0.to_le_bytes());
        hash.update(self.changed.1.to_le_bytes());
    }
}

impl Directory {
    pub fn rename(&self, name: &str, target: &Self, new_name: &str) -> Result<()> {
        #[cfg(test)]
        self.inject("rename")?;
        name_valid(name)?;
        name_valid(new_name)?;
        self.validate()?;
        target.validate()?;
        fs::renameat_with(
            &self.file,
            name,
            &target.file,
            new_name,
            RenameFlags::NOREPLACE,
        )
        .map_err(errno)
    }
}

#[cfg(test)]
mod tests {
    use super::super::Error;
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    fn temporary_root() -> tempfile::TempDir {
        tempfile::Builder::new()
            .permissions(std::fs::Permissions::from_mode(0o700))
            .tempdir()
            .unwrap()
    }

    #[test]
    fn immutable_publication_refuses_overwrite_without_consuming_the_stage() {
        let temp = temporary_root();
        let root = Directory::root(temp.path(), false).unwrap();
        let staging = root.child("staging", true).unwrap();
        let objects = root.child("objects", true).unwrap();
        staging.write_new("pending", b"new").unwrap();
        objects.write_new("existing", b"old").unwrap();
        assert_eq!(
            staging.rename("pending", &objects, "existing"),
            Err(Error::Busy)
        );
        assert_eq!(staging.small("pending", 3).unwrap(), b"new");
        assert_eq!(objects.small("existing", 3).unwrap(), b"old");
        staging.rename("pending", &objects, "fresh").unwrap();
        staging.sync().unwrap();
        objects.sync().unwrap();
        assert!(!staging.present("pending").unwrap());
        assert_eq!(objects.small("fresh", 3).unwrap(), b"new");
    }

    #[test]
    fn immutable_publication_retains_the_original_rename_failure_boundary() {
        let temp = temporary_root();
        let root = Directory::root(temp.path(), false).unwrap();
        let staging = root.child("staging", true).unwrap();
        let objects = root.child("objects", true).unwrap();
        staging.write_new("pending", b"new").unwrap();
        root.fail_after("rename", 0);
        assert_eq!(
            staging.rename("pending", &objects, "fresh"),
            Err(Error::Unavailable)
        );
        assert_eq!(staging.small("pending", 3).unwrap(), b"new");
        assert!(!objects.present("fresh").unwrap());
    }
}
