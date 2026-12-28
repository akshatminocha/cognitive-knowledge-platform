/**
 * Lightweight, zero-dependency ZIP encoder & decoder for Manifest V3 extensions.
 * Leverages native browser CompressionStream / DecompressionStream ('deflate-raw').
 */

// Precomputed CRC32 lookup table
const CRC_TABLE = new Uint32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let k = 0; k < 8; k++) {
    c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
  }
  CRC_TABLE[i] = c;
}

export function computeCrc32(bytes) {
  let crc = 0xFFFFFFFF;
  for (let i = 0; i < bytes.length; i++) {
    crc = (crc >>> 8) ^ CRC_TABLE[(crc ^ bytes[i]) & 0xFF];
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

/**
 * Compresses bytes using native browser CompressionStream('deflate-raw').
 */
export async function deflateRaw(bytes) {
  const cs = new CompressionStream('deflate-raw');
  const writer = cs.writable.getWriter();
  writer.write(bytes);
  writer.close();

  const chunks = [];
  const reader = cs.readable.getReader();
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
  }

  const totalLength = chunks.reduce((acc, c) => acc + c.length, 0);
  const result = new Uint8Array(totalLength);
  let offset = 0;
  for (const c of chunks) {
    result.set(c, offset);
    offset += c.length;
  }
  return result;
}

/**
 * Decompresses bytes using native browser DecompressionStream('deflate-raw').
 */
export async function inflateRaw(bytes) {
  const ds = new DecompressionStream('deflate-raw');
  const writer = ds.writable.getWriter();
  writer.write(bytes);
  writer.close();

  const chunks = [];
  const reader = ds.readable.getReader();
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
  }

  const totalLength = chunks.reduce((acc, c) => acc + c.length, 0);
  const result = new Uint8Array(totalLength);
  let offset = 0;
  for (const c of chunks) {
    result.set(c, offset);
    offset += c.length;
  }
  return result;
}

/**
 * Creates a valid ZIP / .uka archive from a list of file entries.
 * @param {Array<{name: string, data: string | Uint8Array}>} entries
 * @returns {Promise<Uint8Array>}
 */
export async function createZip(entries) {
  const textEncoder = new TextEncoder();
  const localChunks = [];
  const centralChunks = [];
  let offset = 0;

  for (const entry of entries) {
    const nameBytes = textEncoder.encode(entry.name);
    const dataBytes = typeof entry.data === 'string'
      ? textEncoder.encode(entry.data)
      : (entry.data instanceof Uint8Array ? entry.data : new Uint8Array(entry.data));

    const crc = computeCrc32(dataBytes);
    const compressed = await deflateRaw(dataBytes);

    // Local file header (30 bytes + name length)
    const lh = new Uint8Array(30 + nameBytes.length);
    const dvLh = new DataView(lh.buffer);
    dvLh.setUint32(0, 0x04034b50, true); // signature
    dvLh.setUint16(4, 20, true);         // version needed (2.0)
    dvLh.setUint16(6, 0, true);          // flags
    dvLh.setUint16(8, 8, true);          // compression method (8 = deflate)
    dvLh.setUint16(10, 0, true);         // mod time
    dvLh.setUint16(12, 0, true);         // mod date
    dvLh.setUint32(14, crc, true);       // crc32
    dvLh.setUint32(18, compressed.length, true); // compressed size
    dvLh.setUint32(22, dataBytes.length, true);  // uncompressed size
    dvLh.setUint16(26, nameBytes.length, true);  // file name length
    dvLh.setUint16(28, 0, true);         // extra field length
    lh.set(nameBytes, 30);

    localChunks.push(lh);
    localChunks.push(compressed);

    // Central directory file header (46 bytes + name length)
    const ch = new Uint8Array(46 + nameBytes.length);
    const dvCh = new DataView(ch.buffer);
    dvCh.setUint32(0, 0x02014b50, true); // signature
    dvCh.setUint16(4, 20, true);         // version made by
    dvCh.setUint16(6, 20, true);         // version needed
    dvCh.setUint16(8, 0, true);          // flags
    dvCh.setUint16(10, 8, true);         // compression method (8)
    dvCh.setUint16(12, 0, true);         // mod time
    dvCh.setUint16(14, 0, true);         // mod date (2 bytes)
    dvCh.setUint32(16, crc, true);       // crc32
    dvCh.setUint32(20, compressed.length, true); // compressed size
    dvCh.setUint32(24, dataBytes.length, true);  // uncompressed size
    dvCh.setUint16(28, nameBytes.length, true);  // file name length
    dvCh.setUint16(30, 0, true);         // extra field length
    dvCh.setUint16(32, 0, true);         // comment length
    dvCh.setUint16(34, 0, true);         // disk number
    dvCh.setUint16(36, 0, true);         // internal attrs
    dvCh.setUint32(38, 0, true);         // external attrs
    dvCh.setUint32(42, offset, true);    // local header offset
    ch.set(nameBytes, 46);

    centralChunks.push(ch);
    offset += lh.length + compressed.length;
  }

  const centralDirSize = centralChunks.reduce((acc, c) => acc + c.length, 0);
  const centralDirOffset = offset;

  // End of Central Directory Record (22 bytes)
  const eocd = new Uint8Array(22);
  const dvEocd = new DataView(eocd.buffer);
  dvEocd.setUint32(0, 0x06054b50, true); // signature
  dvEocd.setUint16(4, 0, true);          // disk number
  dvEocd.setUint16(6, 0, true);          // start disk
  dvEocd.setUint16(8, entries.length, true);  // entries on disk
  dvEocd.setUint16(10, entries.length, true); // total entries
  dvEocd.setUint32(12, centralDirSize, true); // central dir size
  dvEocd.setUint32(16, centralDirOffset, true); // central dir offset
  dvEocd.setUint16(20, 0, true);         // comment length

  // Assemble final binary buffer
  const allChunks = [...localChunks, ...centralChunks, eocd];
  const totalLength = allChunks.reduce((acc, c) => acc + c.length, 0);
  const finalZip = new Uint8Array(totalLength);
  let pos = 0;
  for (const chunk of allChunks) {
    finalZip.set(chunk, pos);
    pos += chunk.length;
  }
  return finalZip;
}

/**
 * Reads and unpacks a ZIP / .uka archive from an ArrayBuffer or Uint8Array.
 * @param {ArrayBuffer | Uint8Array} buffer
 * @returns {Promise<Array<{name: string, data: Uint8Array, text: () => string}>>}
 */
export async function readZip(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const textDecoder = new TextDecoder('utf-8');

  // 1. Locate End of Central Directory (EOCD) signature 0x06054b50 from end
  let eocdOffset = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65557); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) {
      eocdOffset = i;
      break;
    }
  }

  if (eocdOffset === -1) {
    throw new Error('Invalid archive: End of Central Directory signature not found');
  }

  const totalEntries = dv.getUint16(eocdOffset + 10, true);
  const centralDirOffset = dv.getUint32(eocdOffset + 16, true);

  const results = [];
  let cPos = centralDirOffset;

  for (let entryIdx = 0; entryIdx < totalEntries; entryIdx++) {
    if (dv.getUint32(cPos, true) !== 0x02014b50) {
      throw new Error(`Corrupt central directory entry at offset ${cPos}`);
    }

    const method = dv.getUint16(cPos + 10, true);
    const compressedSize = dv.getUint32(cPos + 20, true);
    const uncompressedSize = dv.getUint32(cPos + 24, true);
    const nameLen = dv.getUint16(cPos + 28, true);
    const extraLen = dv.getUint16(cPos + 30, true);
    const commentLen = dv.getUint16(cPos + 32, true);
    const localHeaderOffset = dv.getUint32(cPos + 42, true);

    const nameBytes = bytes.subarray(cPos + 46, cPos + 46 + nameLen);
    const fileName = textDecoder.decode(nameBytes);

    // Read local header to calculate data start offset
    if (dv.getUint32(localHeaderOffset, true) !== 0x04034b50) {
      throw new Error(`Corrupt local file header for ${fileName}`);
    }
    const localNameLen = dv.getUint16(localHeaderOffset + 26, true);
    const localExtraLen = dv.getUint16(localHeaderOffset + 28, true);
    const dataStart = localHeaderOffset + 30 + localNameLen + localExtraLen;
    const rawData = bytes.subarray(dataStart, dataStart + compressedSize);

    let fileData;
    if (method === 0) {
      // Stored (no compression)
      fileData = rawData;
    } else if (method === 8) {
      // Deflated
      fileData = await inflateRaw(rawData);
    } else {
      throw new Error(`Unsupported compression method ${method} for file ${fileName}`);
    }

    results.push({
      name: fileName,
      data: fileData,
      size: uncompressedSize,
      text: () => textDecoder.decode(fileData),
    });

    cPos += 46 + nameLen + extraLen + commentLen;
  }

  return results;
}
