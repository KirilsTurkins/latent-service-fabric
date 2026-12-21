//! Stricter reload semantics layered on the bootstrap permission checks: every
//! retained ancestor and the leaf name must still identify the opened object.
use crate::{platform, ProtectedFilePolicy};
use latent_core::{PlatformError, PlatformErrorCode};
use rustix::fs::{self, AtFlags, Mode, OFlags};
use std::{ffi::OsString, fs::File, io::Read, os::unix::fs::MetadataExt, path::Path};
use zeroize::Zeroizing;

struct Anchor {
    file: File,
    name: OsString,
    identity: (u64, u64),
}

/// Trusted control-path owner. It creates no directory or worker and exposes no
/// guest path lookup. The caller must bound the number of roots and file reads.
pub struct ProtectedRoot {
    chain: Vec<Anchor>,
    uid: u32,
    gid: u32,
}

/// Named mutable file identity owned by the same protected root. The engine
/// takes the descriptor; its control owner retains this fence and checks it on
/// every storage job. This value never permits opening a different root/name.
pub struct ProtectedMutableFile {
    name: String,
    root_identity: (u64, u64),
    file_identity: (u64, u64),
    maximum_bytes: u64,
    created: bool,
}

impl ProtectedMutableFile {
    /// Observed successful exclusive creation by this retained protected root.
    /// Reopening an empty file or permitting creation in configuration does not
    /// establish this fact. The store must also verify its other owner anchors.
    #[must_use]
    pub const fn was_created(&self) -> bool {
        self.created
    }
}

impl ProtectedMutableFile {
    /// Opened object description only. It grants no path lookup, writer or
    /// Fresh authority; the original root still must check this exact fence.
    #[must_use]
    pub const fn identity(&self) -> (u64, u64) {
        self.file_identity
    }
}

impl ProtectedRoot {
    pub fn open(path: &Path) -> Result<Self, PlatformError> {
        if !path.is_absolute() {
            return Err(failure());
        }
        let absolute = platform::absolute(path).map_err(|()| failure())?;
        let parts = platform::normal_components(&absolute).map_err(|()| failure())?;
        if parts.is_empty() || parts.len() > 64 {
            return Err(failure());
        }
        let uid = rustix::process::geteuid().as_raw();
        let gid = rustix::process::getegid().as_raw();
        let mut chain = Vec::with_capacity(parts.len() + 1);
        let file = File::from(
            fs::open("/", platform::directory_flags(), Mode::empty()).map_err(|_| failure())?,
        );
        let (metadata, _) = platform::checked_directory(&file, uid, gid).map_err(|()| failure())?;
        chain.push(Anchor {
            file,
            name: OsString::new(),
            identity: (metadata.dev(), metadata.ino()),
        });
        for name in parts {
            let file = File::from(
                fs::openat(
                    &chain.last().expect("root anchor").file,
                    &name,
                    platform::directory_flags(),
                    Mode::empty(),
                )
                .map_err(|_| failure())?,
            );
            let (metadata, _) =
                platform::checked_directory(&file, uid, gid).map_err(|()| failure())?;
            chain.push(Anchor {
                file,
                name,
                identity: (metadata.dev(), metadata.ino()),
            });
        }
        let root = Self { chain, uid, gid };
        root.check()?;
        Ok(root)
    }

    /// Identity metadata only; never derives a public digest from secret bytes.
    #[must_use]
    pub fn identity(&self) -> (u64, u64) {
        self.chain.last().expect("root anchor").identity
    }

    /// Compare actual retained ancestor identities on a bounded control worker.
    /// Siblings may share ancestors; neither final root may be the other root
    /// or appear anywhere in its anchored ancestry. Revalidate both chains
    /// before and after comparison, including owner/mode and named-inode fences.
    /// No file or descriptor escapes through this metadata-only operation.
    pub fn is_separate_from(&self, other: &Self) -> Result<bool, PlatformError> {
        self.check()?;
        other.check()?;
        let this_root = self.identity();
        let other_root = other.identity();
        let separate = !self
            .chain
            .iter()
            .any(|anchor| anchor.identity == other_root)
            && !other
                .chain
                .iter()
                .any(|anchor| anchor.identity == this_root);
        self.check()?;
        other.check()?;
        Ok(separate)
    }

    /// Verify the installed node owns a private writable directory. Uses the
    /// already opened inode without creating a file or changing permissions.
    pub fn require_private_owner(&self) -> Result<(), PlatformError> {
        self.check()?;
        let root = self.chain.last().expect("root anchor");
        let metadata = root.file.metadata().map_err(|_| failure())?;
        if metadata.uid() != self.uid
            || metadata.gid() != self.gid
            || metadata.mode() & 0o7777 != 0o700
        {
            return Err(failure());
        }
        self.check()
    }

    /// Query the filesystem of the retained descriptor, not a replacement path.
    pub fn filesystem_type(&self) -> Result<u64, PlatformError> {
        self.check()?;
        let info =
            fs::fstatfs(&self.chain.last().expect("root anchor").file).map_err(|_| failure())?;
        let kind = u64::try_from(info.f_type).map_err(|_| failure())?;
        self.check()?;
        Ok(kind)
    }

    /// Require a physically empty retained root, including no old empty file,
    /// owner lock, link, directory or interrupted initialization entry. This
    /// bounded descriptor walk grants no permission to create or replace a
    /// file; exclusive creation and later exact named-inode fences remain
    /// mandatory. Run on the admitted fixed control worker.
    pub fn check_empty(&self) -> Result<(), PlatformError> {
        self.check_exact_mutable_files(&[])
    }

    /// Require exactly these at most four actual mutable-file fences in this
    /// root. Unknown names refuse immediately; every expected file must be
    /// present once and still pass its original type/owner/link/inode checks.
    /// A fresh directory descriptor gives each bounded walk its own offset.
    /// Directory content changes during the walk refuse conservatively.
    pub fn check_exact_mutable_files(
        &self,
        expected: &[&ProtectedMutableFile],
    ) -> Result<(), PlatformError> {
        if expected.len() > 4
            || expected.iter().enumerate().any(|(index, fence)| {
                fence.root_identity != self.identity()
                    || expected[..index].iter().any(|old| old.name == fence.name)
            })
        {
            return Err(state_failure());
        }
        self.check_mutable_files(expected)?;
        let directory = File::from(
            fs::openat(
                &self.chain.last().expect("root anchor").file,
                ".",
                platform::directory_flags(),
                Mode::empty(),
            )
            .map_err(|_| state_failure())?,
        );
        let (before, _) = platform::checked_directory(&directory, self.uid, self.gid)
            .map_err(|()| state_failure())?;
        if (before.dev(), before.ino()) != self.identity() {
            return Err(state_failure());
        }
        let mut scratch = [std::mem::MaybeUninit::<u8>::uninit(); 1024];
        let mut entries = fs::RawDir::new(&directory, &mut scratch);
        let mut seen = [false; 4];
        let mut count = 0;
        while let Some(entry) = entries.next() {
            let entry = entry.map_err(|_| state_failure())?;
            count += 1;
            if count > expected.len() + 2 {
                return Err(state_failure());
            }
            let name = entry.file_name().to_bytes();
            if name == b"." || name == b".." {
                continue;
            }
            let index = expected
                .iter()
                .position(|fence| fence.name.as_bytes() == name)
                .ok_or_else(state_failure)?;
            if seen[index] || entry.ino() != expected[index].file_identity.1 {
                return Err(state_failure());
            }
            seen[index] = true;
        }
        if seen[..expected.len()].iter().any(|present| !present) {
            return Err(state_failure());
        }
        let after = directory.metadata().map_err(|_| state_failure())?;
        let contents = |metadata: &std::fs::Metadata| {
            (
                metadata.dev(),
                metadata.ino(),
                metadata.mtime(),
                metadata.mtime_nsec(),
                metadata.ctime(),
                metadata.ctime_nsec(),
            )
        };
        if contents(&before) != contents(&after) {
            return Err(state_failure());
        }
        self.check_mutable_files(expected)
    }

    /// Open an explicitly configured engine file without truncation, following
    /// links or creating parent directories. Initialization is create-new only;
    /// an existing failed database is never replaced by an empty descriptor.
    /// Runs on the fixed storage control worker, not an async/guest poller.
    pub fn open_mutable_file(
        &self,
        name: &str,
        maximum_bytes: u64,
        create: bool,
    ) -> Result<(File, ProtectedMutableFile), PlatformError> {
        if !valid_leaf(name) || maximum_bytes == 0 || maximum_bytes > 1_073_741_824 {
            return Err(state_failure());
        }
        self.check().map_err(|_| state_failure())?;
        let directory = &self.chain.last().expect("root anchor").file;
        let flags = OFlags::RDWR | OFlags::NOFOLLOW | OFlags::CLOEXEC | OFlags::NONBLOCK;
        let (file, created) = match fs::openat(directory, name, flags, Mode::empty()) {
            Ok(descriptor) => (File::from(descriptor), false),
            Err(rustix::io::Errno::NOENT) if create => {
                let descriptor = fs::openat(
                    directory,
                    name,
                    flags | OFlags::CREATE | OFlags::EXCL,
                    Mode::RUSR | Mode::WUSR,
                )
                .map_err(|_| state_failure())?;
                let file = File::from(descriptor);
                file.sync_all().map_err(|_| state_failure())?;
                directory.sync_all().map_err(|_| state_failure())?;
                (file, true)
            }
            Err(_) => return Err(state_failure()),
        };
        platform::require_mode_only_permissions(&file).map_err(|()| state_failure())?;
        let metadata = file.metadata().map_err(|_| state_failure())?;
        mutable_metadata(&metadata, self.uid, maximum_bytes)?;
        let fence = ProtectedMutableFile {
            name: name.into(),
            root_identity: self.identity(),
            file_identity: (metadata.dev(), metadata.ino()),
            maximum_bytes,
            created,
        };
        self.check_mutable_file(&fence)?;
        Ok((file, fence))
    }

    /// Explicit offline output creation. An existing leaf, failed staging file
    /// or substituted name always refuses; this operation never reopens or
    /// truncates it. Runs on the same bounded physical control worker.
    /// Create a new explicitly configured mutable leaf, refusing every existing
    /// entry, including an empty or malformed file. Retain the returned fence
    /// with the descriptor and check it before each bounded control operation.
    /// This performs file and directory synchronization on the storage worker.
    /// A failed initialization never removes or replaces the created leaf.
    pub fn create_mutable_file(
        &self,
        name: &str,
        maximum_bytes: u64,
    ) -> Result<(File, ProtectedMutableFile), PlatformError> {
        if !valid_leaf(name) || maximum_bytes == 0 || maximum_bytes > 1_073_741_824 {
            return Err(state_failure());
        }
        self.check().map_err(|_| state_failure())?;
        let directory = &self.chain.last().expect("root anchor").file;
        let descriptor = fs::openat(
            directory,
            name,
            OFlags::RDWR
                | OFlags::CREATE
                | OFlags::EXCL
                | OFlags::NOFOLLOW
                | OFlags::CLOEXEC
                | OFlags::NONBLOCK,
            Mode::RUSR | Mode::WUSR,
        )
        .map_err(|_| state_failure())?;
        let file = File::from(descriptor);
        platform::require_mode_only_permissions(&file).map_err(|()| state_failure())?;
        let metadata = file.metadata().map_err(|_| state_failure())?;
        mutable_metadata(&metadata, self.uid, maximum_bytes)?;
        let fence = ProtectedMutableFile {
            name: name.into(),
            root_identity: self.identity(),
            file_identity: (metadata.dev(), metadata.ino()),
            maximum_bytes,
            created: true,
        };
        file.sync_all().map_err(|_| state_failure())?;
        directory.sync_all().map_err(|_| state_failure())?;
        self.check_mutable_file(&fence)?;
        Ok((file, fence))
    }

    /// Validate permissions, type, bounded file length and the current named
    /// inode/ancestor chain before accepting a storage operation. Engine locking
    /// and qualified filesystem/durability selection belong to the store owner.
    pub fn check_mutable_file(&self, fence: &ProtectedMutableFile) -> Result<(), PlatformError> {
        self.check_mutable_files(&[fence])
    }

    /// Check the entire live ancestor chain on both sides of each file.
    /// The closing check of one file is the opening check of its neighbour.
    /// There is no intervening storage operation and no cached validation.
    pub fn check_mutable_files(
        &self,
        files: &[&ProtectedMutableFile],
    ) -> Result<(), PlatformError> {
        if files.len() > 4 {
            return Err(state_failure());
        }
        self.check().map_err(|_| state_failure())?;
        for file in files {
            self.check_leaf(file)?;
            self.check().map_err(|_| state_failure())?;
        }
        Ok(())
    }

    fn check_leaf(&self, fence: &ProtectedMutableFile) -> Result<(), PlatformError> {
        if fence.root_identity != self.identity() {
            return Err(state_failure());
        }
        let directory = &self.chain.last().expect("root anchor").file;
        let file = File::from(
            fs::openat(
                directory,
                &fence.name,
                OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC | OFlags::NONBLOCK,
                Mode::empty(),
            )
            .map_err(|_| state_failure())?,
        );
        platform::require_mode_only_permissions(&file).map_err(|()| state_failure())?;
        let metadata = file.metadata().map_err(|_| state_failure())?;
        mutable_metadata(&metadata, self.uid, fence.maximum_bytes)?;
        if (metadata.dev(), metadata.ino()) != fence.file_identity {
            return Err(state_failure());
        }
        let named = fs::statat(directory, &fence.name, AtFlags::SYMLINK_NOFOLLOW)
            .map_err(|_| state_failure())?;
        if (named.st_dev, named.st_ino) != fence.file_identity {
            return Err(state_failure());
        }
        Ok(())
    }

    fn check(&self) -> Result<(), PlatformError> {
        if rustix::process::geteuid().as_raw() != self.uid
            || rustix::process::getegid().as_raw() != self.gid
        {
            return Err(failure());
        }
        for (index, anchor) in self.chain.iter().enumerate() {
            // The retained descriptor pins the inode. Check its ACL every
            // time, and take identity, type and permissions from a single
            // no-follow observation of that same inode under its parent.
            platform::require_mode_only_permissions(&anchor.file).map_err(|()| failure())?;
            let actual = if index == 0 {
                fs::fstat(&anchor.file)
            } else {
                fs::statat(
                    &self.chain[index - 1].file,
                    &anchor.name,
                    AtFlags::SYMLINK_NOFOLLOW,
                )
            }
            .map_err(|_| failure())?;
            if actual.st_nlink == 0 || (actual.st_dev, actual.st_ino) != anchor.identity {
                return Err(failure());
            }
            let private = platform::directory_permissions(
                actual.st_mode,
                actual.st_uid,
                actual.st_gid,
                self.uid,
                self.gid,
            )
            .map_err(|()| failure())?;
            if index + 1 == self.chain.len() && (!private || actual.st_mode & 0o022 != 0) {
                return Err(failure());
            }
        }
        Ok(())
    }

    /// Read one explicitly configured leaf. This runs on a bounded blocking
    /// control worker, never on an activation or async executor thread.
    pub fn read(
        &self,
        name: &str,
        maximum_bytes: usize,
    ) -> Result<Zeroizing<Vec<u8>>, PlatformError> {
        self.read_with_checkpoint(name, maximum_bytes, || {})
    }

    fn read_with_checkpoint(
        &self,
        name: &str,
        maximum_bytes: usize,
        checkpoint: impl FnOnce(),
    ) -> Result<Zeroizing<Vec<u8>>, PlatformError> {
        if name.is_empty()
            || name.len() > 255
            || name == "."
            || name == ".."
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            || maximum_bytes == 0
            || maximum_bytes > 1024 * 1024
        {
            return Err(failure());
        }
        self.check()?;
        let directory = &self.chain.last().expect("root anchor").file;
        let mut file = File::from(
            fs::openat(
                directory,
                name,
                OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC | OFlags::NONBLOCK,
                Mode::empty(),
            )
            .map_err(|_| failure())?,
        );
        platform::require_mode_only_permissions(&file).map_err(|()| failure())?;
        let before = file.metadata().map_err(|_| failure())?;
        platform::validate_file(
            &before,
            ProtectedFilePolicy::Secret,
            self.uid,
            self.gid,
            maximum_bytes as u64,
            true,
        )
        .map_err(|()| failure())?;
        let snapshot = platform::Snapshot::from(&before);
        checkpoint();
        // Allocate once within the advertised bound, including an overflow
        // sentinel. Every error path wipes the initialized secret bytes.
        let mut bytes = Zeroizing::new(vec![
            0;
            usize::try_from(before.len()).map_err(|_| failure())?
                + 1
        ]);
        let mut length = 0;
        while length < bytes.len() {
            let count = file.read(&mut bytes[length..]).map_err(|_| failure())?;
            if count == 0 {
                break;
            }
            length += count;
        }
        if length > maximum_bytes || before.len() != length as u64 {
            return Err(failure());
        }
        self.check()?;
        platform::require_mode_only_permissions(&file).map_err(|()| failure())?;
        let after = file.metadata().map_err(|_| failure())?;
        let named =
            fs::statat(directory, name, AtFlags::SYMLINK_NOFOLLOW).map_err(|_| failure())?;
        if snapshot != platform::Snapshot::from(&after)
            || (named.st_dev, named.st_ino) != (before.dev(), before.ino())
        {
            return Err(failure());
        }
        bytes.truncate(length);
        Ok(bytes)
    }
}

fn valid_leaf(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 255
        && name != "."
        && name != ".."
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(&byte))
}

fn mutable_metadata(
    metadata: &std::fs::Metadata,
    uid: u32,
    maximum_bytes: u64,
) -> Result<(), PlatformError> {
    if !metadata.is_file()
        || metadata.nlink() != 1
        || metadata.uid() != uid
        || metadata.mode() & 0o7777 != 0o600
        || metadata.len() > maximum_bytes
    {
        return Err(state_failure());
    }
    Ok(())
}

fn state_failure() -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::PermissionDenied,
        message: "protected-state-root".into(),
        retryable: false,
        details: Vec::new(),
    }
}

fn failure() -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::PermissionDenied,
        message: "protected-secret-source".into(),
        retryable: false,
        details: Vec::new(),
    }
}

#[cfg(test)]
mod tests;
