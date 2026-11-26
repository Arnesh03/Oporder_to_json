"""
LLM_Parsing.unit_pipeline.decrypt_docx
--------------------------------------
Zero-dependency pure-Python Office Agile ECMA-376 (CDFV2) DOCX Decryptor.
Uses standard `cryptography` and `olefile` (already available in virtualenv)
for 100% offline, air-gapped password decryption of protected Word documents.
"""

from __future__ import annotations
import base64
import hashlib
import io
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Union

import olefile
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend


def decrypt_agile_docx(encrypted_file_path: Union[str, Path], password: str) -> bytes:
    """
    Decrypts an ECMA-376 Agile / Standard encrypted DOCX file using the given password.
    Returns decrypted bytes representing a standard OpenXML DOCX ZIP archive.
    """
    file_str = str(encrypted_file_path)
    if not os.path.exists(file_str):
        raise FileNotFoundError(f"Encrypted document not found at: {file_str}")

    ole = olefile.OleFileIO(file_str)
    if not ole.exists("EncryptionInfo") or not ole.exists("EncryptedPackage"):
        ole.close()
        raise ValueError("Not a valid password-protected Office document (missing EncryptionInfo or EncryptedPackage)")

    encryption_info = ole.openstream("EncryptionInfo").read()
    encrypted_package = ole.openstream("EncryptedPackage").read()
    ole.close()

    # Skip 8-byte header (vMajor: 2 bytes, vMinor: 2 bytes, flags: 4 bytes)
    xml_data = encryption_info[8:]
    root = ET.fromstring(xml_data)

    ns = {
        "e": "http://schemas.microsoft.com/office/2006/encryption",
        "p": "http://schemas.microsoft.com/office/2006/keyEncryptor/password",
    }

    key_data = root.find(".//e:keyData", ns)
    if key_data is None:
        raise ValueError("Malformed EncryptionInfo: missing keyData element")

    key_bits = int(key_data.attrib.get("keyBits", "256"))
    hash_algo = key_data.attrib.get("hashAlgorithm", "SHA512")
    key_salt = base64.b64decode(key_data.attrib.get("saltValue"))

    enc_key = root.find(".//p:encryptedKey", ns)
    if enc_key is None:
        raise ValueError("Malformed EncryptionInfo: missing encryptedKey element")

    p_spin_count = int(enc_key.attrib.get("spinCount", "100000"))
    p_salt = base64.b64decode(enc_key.attrib.get("saltValue"))
    p_key_bits = int(enc_key.attrib.get("keyBits", "256"))
    p_hash_algo = enc_key.attrib.get("hashAlgorithm", "SHA512")
    p_encrypted_key_val = base64.b64decode(enc_key.attrib.get("encryptedKeyValue"))

    hash_fn = getattr(hashlib, p_hash_algo.lower(), hashlib.sha512)

    # Step 1: Initial hash of password salt + password UTF-16LE
    password_bytes = password.encode("utf-16le")
    h = hash_fn(p_salt + password_bytes).digest()

    # Step 2: Spin count hashing iterations
    for i in range(p_spin_count):
        h = hash_fn(i.to_bytes(4, "little") + h).digest()

    # Step 3: Derive key to decrypt master package key
    # Block key constant: 0x14, 0x6e, 0x0b, 0xe7, 0xab, 0xac, 0xd0, 0xd6
    block_key = bytes([0x14, 0x6e, 0x0b, 0xe7, 0xab, 0xac, 0xd0, 0xd6])
    h_final = hash_fn(h + block_key).digest()
    key_for_key = h_final[:(p_key_bits // 8)]

    # Decrypt encryptedKeyValue using AES-CBC with IV = p_salt
    cipher = Cipher(algorithms.AES(key_for_key), modes.CBC(p_salt[:16]), backend=default_backend())
    decryptor = cipher.decryptor()
    decrypted_key_val = decryptor.update(p_encrypted_key_val) + decryptor.finalize()
    package_key = decrypted_key_val[:(key_bits // 8)]

    # Step 4: Decrypt EncryptedPackage stream in 4096-byte segments
    package_len = int.from_bytes(encrypted_package[:8], "little")
    encrypted_data = encrypted_package[8:]

    SEGMENT_SIZE = 4096
    decrypted_package = bytearray()

    for seg_idx, offset in enumerate(range(0, len(encrypted_data), SEGMENT_SIZE)):
        seg_chunk = encrypted_data[offset:offset + SEGMENT_SIZE]
        if not seg_chunk:
            break
        # Segment IV: hash(key_salt + seg_idx_4bytes)[:16]
        seg_iv = hash_fn(key_salt + seg_idx.to_bytes(4, "little")).digest()[:16]
        cipher = Cipher(algorithms.AES(package_key), modes.CBC(seg_iv), backend=default_backend())
        decryptor = cipher.decryptor()
        decrypted_seg = decryptor.update(seg_chunk) + decryptor.finalize()
        decrypted_package.extend(decrypted_seg)

    return bytes(decrypted_package[:package_len])

