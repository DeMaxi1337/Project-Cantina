//! Reliable save storage for Shufflepuck Cantina (`data.dat`).
//!
//! Features:
//! - Atomic writes (`data.dat.tmp` -> `data.dat`) with automatic `.bak` backup
//! - Pure-Rust CRC32 integrity envelope (`CSAV`)
//! - Automatic fallback to `data.dat.bak` if primary save is empty or corrupted
//! - Transparent reading of legacy raw `data.dat` files from the original 2013 APK

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

pub const PRIMARY_FILE: &str = "data.dat";
pub const BACKUP_FILE: &str = "data.dat.bak";
pub const TEMP_FILE: &str = "data.dat.tmp";

const MAGIC: &[u8; 4] = b"CSAV";
const VERSION: u16 = 1;
const HEADER_LEN: usize = 16;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SaveSource {
    /// Verified `CSAV` envelope from `data.dat`.
    Primary,
    /// Recovered from `data.dat.bak` after primary was missing/corrupted.
    Backup,
    /// Original unwrapped `data.dat` from the 2013 APK.
    LegacyRaw,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LoadedSave {
    pub payload: Vec<u8>,
    pub source: SaveSource,
}

#[derive(Debug)]
pub enum SaveError {
    EmptyPayload,
    Corrupted(&'static str),
    NotFound,
    Io(io::Error),
}

impl From<io::Error> for SaveError {
    fn from(e: io::Error) -> Self {
        Self::Io(e)
    }
}

/// Pure-Rust IEEE 802.3 CRC32 (no external dependencies).
pub fn crc32(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
        }
    }
    !crc
}

/// Wraps raw `data.dat` payload in a `CSAV` integrity envelope.
pub fn encode_envelope(payload: &[u8]) -> Result<Vec<u8>, SaveError> {
    if payload.is_empty() {
        return Err(SaveError::EmptyPayload);
    }
    let checksum = crc32(payload);
    let mut out = Vec::with_capacity(HEADER_LEN + payload.len());
    out.extend_from_slice(MAGIC);
    out.extend_from_slice(&VERSION.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&checksum.to_le_bytes());
    out.extend_from_slice(&(payload.len() as u32).to_le_bytes());
    out.extend_from_slice(payload);
    Ok(out)
}

/// Decodes either a `CSAV` envelope (verifying CRC32 + length) or a legacy raw `data.dat`.
pub fn decode_envelope(raw: &[u8]) -> Result<(Vec<u8>, bool), SaveError> {
    if raw.is_empty() {
        return Err(SaveError::EmptyPayload);
    }
    if raw.len() >= 4 && &raw[0..4] == MAGIC {
        if raw.len() < HEADER_LEN {
            return Err(SaveError::Corrupted("truncated CSAV header"));
        }
        let version = u16::from_le_bytes([raw[4], raw[5]]);
        if version != VERSION {
            return Err(SaveError::Corrupted("unsupported CSAV version"));
        }
        let expected_crc = u32::from_le_bytes([raw[8], raw[9], raw[10], raw[11]]);
        let expected_len = u32::from_le_bytes([raw[12], raw[13], raw[14], raw[15]]) as usize;
        let payload = &raw[HEADER_LEN..];
        if payload.len() != expected_len || expected_len == 0 {
            return Err(SaveError::Corrupted("CSAV payload length mismatch"));
        }
        if crc32(payload) != expected_crc {
            return Err(SaveError::Corrupted("CSAV CRC32 mismatch"));
        }
        Ok((payload.to_vec(), true))
    } else {
        Ok((raw.to_vec(), false))
    }
}

pub struct SaveStore {
    dir: PathBuf,
}

impl SaveStore {
    pub fn new(dir: impl Into<PathBuf>) -> Self {
        Self { dir: dir.into() }
    }

    pub fn primary_path(&self) -> PathBuf {
        self.dir.join(PRIMARY_FILE)
    }

    pub fn backup_path(&self) -> PathBuf {
        self.dir.join(BACKUP_FILE)
    }

    fn temp_path(&self) -> PathBuf {
        self.dir.join(TEMP_FILE)
    }

    /// Atomically writes `payload` to `data.dat`, preserving the previous valid save in `data.dat.bak`.
    pub fn save_atomic(&self, payload: &[u8]) -> Result<(), SaveError> {
        let encoded = encode_envelope(payload)?;
        fs::create_dir_all(&self.dir)?;

        // 1. Write to temporary file and sync to disk
        let tmp = self.temp_path();
        {
            use std::io::Write;
            let mut f = fs::File::create(&tmp)?;
            f.write_all(&encoded)?;
            f.sync_all()?;
        }

        // 2. If current primary exists and is valid, rotate it to .bak
        let primary = self.primary_path();
        if let Ok(existing) = fs::read(&primary) {
            if decode_envelope(&existing).is_ok() {
                let _ = fs::copy(&primary, self.backup_path());
            }
        }

        // 3. Atomically replace primary (Windows rename requires removing target if present)
        if primary.exists() {
            let _ = fs::remove_file(&primary);
        }
        fs::rename(&tmp, &primary)?;
        Ok(())
    }

    /// Loads `data.dat` with integrity check; falls back to `data.dat.bak` if primary is missing/corrupt.
    pub fn load_with_fallback(&self) -> Result<LoadedSave, SaveError> {
        let primary = self.primary_path();
        if let Ok(raw) = fs::read(&primary) {
            if let Ok((payload, is_envelope)) = decode_envelope(&raw) {
                return Ok(LoadedSave {
                    payload,
                    source: if is_envelope {
                        SaveSource::Primary
                    } else {
                        SaveSource::LegacyRaw
                    },
                });
            }
        }

        let backup = self.backup_path();
        if let Ok(raw) = fs::read(&backup) {
            if let Ok((payload, _)) = decode_envelope(&raw) {
                return Ok(LoadedSave {
                    payload,
                    source: SaveSource::Backup,
                });
            }
        }

        Err(SaveError::NotFound)
    }

    /// Exports the current valid save payload to `dst`.
    pub fn export_to(&self, dst: &Path) -> Result<SaveSource, SaveError> {
        let loaded = self.load_with_fallback()?;
        if let Some(parent) = dst.parent() {
            fs::create_dir_all(parent)?;
        }
        let encoded = encode_envelope(&loaded.payload)?;
        fs::write(dst, encoded)?;
        Ok(loaded.source)
    }

    /// Validates and imports a save file from `src` (rotating existing save to `.bak`).
    pub fn import_from(&self, src: &Path) -> Result<(), SaveError> {
        let raw = fs::read(src)?;
        let (payload, _) = decode_envelope(&raw)?;
        self.save_atomic(&payload)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_dir(tag: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("cantina_save_{tag}_{nanos}"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn atomic_save_rotates_backup_and_recovers_on_corruption() {
        let dir = temp_dir("recover");
        let store = SaveStore::new(&dir);

        store.save_atomic(b"save_v1_credz_250").unwrap();
        store.save_atomic(b"save_v2_credz_500").unwrap();

        let ok = store.load_with_fallback().unwrap();
        assert_eq!(ok.source, SaveSource::Primary);
        assert_eq!(ok.payload, b"save_v2_credz_500");

        // Corrupt primary save (simulate power loss / partial write)
        let mut bad = fs::read(store.primary_path()).unwrap();
        let last = bad.len() - 1;
        bad[last] ^= 0xFF;
        fs::write(store.primary_path(), bad).unwrap();

        // Must automatically fall back to .bak without crashing
        let recovered = store.load_with_fallback().unwrap();
        assert_eq!(recovered.source, SaveSource::Backup);
        assert_eq!(recovered.payload, b"save_v1_credz_250");

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn reads_legacy_raw_data_dat_and_exports_imports() {
        let dir = temp_dir("legacy");
        let store = SaveStore::new(&dir);

        // Simulate original 2013 unwrapped data.dat
        fs::write(store.primary_path(), b"RAW_2013_DATA_DAT").unwrap();
        let loaded = store.load_with_fallback().unwrap();
        assert_eq!(loaded.source, SaveSource::LegacyRaw);
        assert_eq!(loaded.payload, b"RAW_2013_DATA_DAT");

        // Export and import into a second store
        let export_file = dir.join("exported.dat");
        store.export_to(&export_file).unwrap();

        let dir2 = temp_dir("import");
        let store2 = SaveStore::new(&dir2);
        store2.import_from(&export_file).unwrap();
        let imported = store2.load_with_fallback().unwrap();
        assert_eq!(imported.source, SaveSource::Primary);
        assert_eq!(imported.payload, b"RAW_2013_DATA_DAT");

        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&dir2);
    }

    #[test]
    fn rejects_empty_save_payload() {
        let dir = temp_dir("empty");
        let store = SaveStore::new(&dir);
        assert!(matches!(store.save_atomic(b""), Err(SaveError::EmptyPayload)));
        let _ = fs::remove_dir_all(&dir);
    }
}
