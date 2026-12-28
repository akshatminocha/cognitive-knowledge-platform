/**
 * UKA Packager & Inspector Module.
 * Synthesizes compliant Universal Knowledge Artifact (.uka v0.1) bundles
 * directly in the browser and verifies archive integrity.
 */

import { createZip, readZip } from './zip.js';

/**
 * Computes SHA-256 hex digest for string or Uint8Array.
 */
export async function sha256Hex(data) {
  const bytes = typeof data === 'string'
    ? new TextEncoder().encode(data)
    : (data instanceof Uint8Array ? data : new Uint8Array(data));

  const hashBuffer = await crypto.subtle.digest('SHA-256', bytes);
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map(b => b.toString(16).padStart(2, '0')).join('');
}

function generateUuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = Math.random() * 16 | 0;
    const v = c === 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
}

/**
 * Packages extracted web page data into a valid .uka archive.
 * @param {Object} clipData
 * @returns {Promise<{blob: Blob, buffer: Uint8Array, manifest: Object, bundleId: string}>}
 */
export async function packageWebPageToUka(clipData) {
  const bundleId = `uka_${generateUuid().replace(/-/g, '').slice(0, 16)}`;
  const now = new Date().toISOString();
  const domain = clipData.schemaDomain || 'healthtech';

  // 1. Synthesize context.md (Layer 1 Human & Zero-Shot AI Read Tier)
  const contextMdLines = [
    `# ${clipData.title || 'Untitled Web Knowledge Document'}`,
    '',
    `> **Source URL:** [${clipData.url}](${clipData.url})  `,
    `> **Clipped Date:** ${now}  `,
    clipData.author ? `> **Author:** ${clipData.author}  ` : '',
    clipData.publishDate ? `> **Published:** ${clipData.publishDate}  ` : '',
    '',
    '## 1. Executive Summary',
    clipData.summary || clipData.metaDescription || 'No automated summary provided.',
    '',
    '## 2. Distilled Content',
    clipData.content || '',
  ];

  if (clipData.tables && clipData.tables.length > 0) {
    contextMdLines.push('', '## 3. Extracted Tabular Data');
    clipData.tables.forEach((t, i) => {
      contextMdLines.push(`### Table ${i + 1}`, t, '');
    });
  }

  const contextMd = contextMdLines.filter(Boolean).join('\n');

  // 2. Synthesize Graph Subgraph (graph/subgraph.json)
  const pageNodeId = `page_${bundleId}`;
  const nodes = [
    {
      id: pageNodeId,
      labels: ['WebPage'],
      properties: {
        id: pageNodeId,
        title: clipData.title || 'Untitled',
        url: clipData.url || '',
        clipped_at: now,
        author: clipData.author || '',
      },
    },
  ];
  const edges = [];

  if (clipData.author) {
    const authorNodeId = `author_${clipData.author.toLowerCase().replace(/\s+/g, '_')}`;
    nodes.push({
      id: authorNodeId,
      labels: ['Author'],
      properties: { id: authorNodeId, name: clipData.author },
    });
    edges.push({
      id: `rel_author_${bundleId}`,
      type: 'AUTHORED_BY',
      source: pageNodeId,
      target: authorNodeId,
      properties: {},
    });
  }

  // Extract high-confidence domain entities from clipData
  if (Array.isArray(clipData.entities)) {
    clipData.entities.slice(0, 15).forEach((ent, idx) => {
      const entNodeId = `ent_${idx}_${ent.name.toLowerCase().replace(/[^a-z0-9]/g, '_')}`;
      nodes.push({
        id: entNodeId,
        labels: [ent.label || 'DomainConcept'],
        properties: { id: entNodeId, name: ent.name, type: ent.label || 'Entity' },
      });
      edges.push({
        id: `rel_${idx}_mentions`,
        type: 'MENTIONS',
        source: pageNodeId,
        target: entNodeId,
        properties: { occurrences: ent.occurrences || 1 },
      });
    });
  }

  const subgraphJson = JSON.stringify({ nodes, edges, relationships: edges }, null, 2);

  // 3. Synthesize Vector Chunks (vectors/chunks.json)
  const textChunks = chunkText(clipData.content || '', 500, 60);
  const chunksJson = JSON.stringify(
    textChunks.map((chunk, idx) => ({
      chunk_id: `${bundleId}_chunk_${idx}`,
      document_id: bundleId,
      modality: 'text',
      text: chunk,
      index: idx,
      metadata: { source_url: clipData.url, title: clipData.title },
    })),
    null,
    2
  );

  // 4. Synthesize Media Index (media/index.json)
  const mediaIndexJson = JSON.stringify(
    {
      version: '1.0.0',
      assets: (clipData.images || []).map((img, i) => ({
        asset_id: `img_${i}`,
        filename: `media/image_${i}.jpg`,
        mime_type: 'image/jpeg',
        modality: 'vision',
        summary: img.alt || 'Web image asset',
        src: img.src,
        width: img.width || 0,
        height: img.height || 0,
      })),
    },
    null,
    2
  );

  // 5. Synthesize Domain Schema (ontology/schema.yaml)
  const schemaYaml = `# Palantir-governed schema descriptor for UKA bundle ${bundleId}
name: ${domain}
version: "1.0.0"
entities:
  - name: WebPage
    label: WebPage
    properties:
      - name: title
        type: string
        required: true
      - name: url
        type: string
        required: true
  - name: DomainConcept
    label: DomainConcept
    properties:
      - name: name
        type: string
        required: true
relationships:
  - name: MENTIONS
    source: WebPage
    target: DomainConcept
`;

  // 6. Build file list and calculate SHA-256 digests
  const textEncoder = new TextEncoder();
  const fileEntries = [
    { path: 'context.md', data: contextMd, type: 'text/markdown' },
    { path: 'ontology/schema.yaml', data: schemaYaml, type: 'application/x-yaml' },
    { path: 'graph/subgraph.json', data: subgraphJson, type: 'application/json' },
    { path: 'vectors/chunks.json', data: chunksJson, type: 'application/json' },
    { path: 'media/index.json', data: mediaIndexJson, type: 'application/json' },
  ];

  // Include structured conversation transcript when captured from AI harnesses (Claude.ai, ChatGPT, Gemini)
  if (Array.isArray(clipData.messages) && clipData.messages.length > 0) {
    const transcriptJson = JSON.stringify(
      clipData.messages.map((m, idx) => ({
        role: m.role === 'assistant' ? 'assistant' : 'user',
        content: m.content || '',
        timestamp: m.timestamp || now,
        metadata: { turn_index: idx, source_host: clipData.host || 'web' },
      })),
      null,
      2
    );
    fileEntries.push({
      path: 'conversations/transcript.json',
      data: transcriptJson,
      type: 'application/json',
    });
  }

  const catalog = [];
  const contentHashes = {};
  for (const f of fileEntries) {
    const bytes = textEncoder.encode(f.data);
    const hash = await sha256Hex(bytes);
    catalog.push({
      path: f.path,
      sha256: hash,
      size_bytes: bytes.length,
      mime_type: f.type,
    });
    contentHashes[f.path] = `sha256:${hash}`;
  }

  // 7. Synthesize Root manifest.json
  const modalities = ['text'];
  if (clipData.tables?.length > 0) modalities.push('tabular');
  if (clipData.images?.length > 0) modalities.push('image');

  const manifest = {
    uka_version: '0.1.0',
    artifact_id: bundleId,
    bundle_id: bundleId,
    title: clipData.title || 'Untitled Knowledge Artifact',
    description: clipData.summary || clipData.metaDescription || `Clipped from ${clipData.url}`,
    created_at: now,
    source: {
      type: 'web_clipper',
      url: clipData.url || '',
      captured_by: 'UKA Chrome Extension v1.0',
    },
    domain,
    modalities,
    files: catalog,
    content_hashes: contentHashes,
    stats: {
      word_count: clipData.wordCount || 0,
      nodes_count: nodes.length,
      edges_count: edges.length,
      chunks_count: textChunks.length,
    },
  };

  const manifestJson = JSON.stringify(manifest, null, 2);

  // 8. Package all entries into ZIP (manifest.json MUST be first for fast streaming read)
  const zipEntries = [
    { name: 'manifest.json', data: manifestJson },
    ...fileEntries.map(f => ({ name: f.path, data: f.data })),
  ];

  const zipBuffer = await createZip(zipEntries);
  const blob = new Blob([zipBuffer], { type: 'application/x-uka+zip' });

  return {
    blob,
    buffer: zipBuffer,
    manifest,
    bundleId,
    fileName: `${sanitizeFilename(clipData.title || 'web_clip')}.uka`,
  };
}

/**
 * Inspects any .uka file from ArrayBuffer, verifying SHA-256 digests and parsing components.
 */
export async function inspectUkaBundle(arrayBuffer) {
  const entries = await readZip(arrayBuffer);
  const entryMap = new Map();
  for (const e of entries) {
    entryMap.set(e.name, e);
  }

  const manifestEntry = entryMap.get('manifest.json');
  if (!manifestEntry) {
    throw new Error('Corrupt UKA archive: missing root manifest.json');
  }

  const manifest = JSON.parse(manifestEntry.text());
  const verificationResults = [];
  let integrityPassed = true;

  // Verify SHA-256 digests against catalog or content_hashes
  if (Array.isArray(manifest.files) && manifest.files.length > 0) {
    for (const fileDef of manifest.files) {
      const actualFile = entryMap.get(fileDef.path);
      if (!actualFile) {
        verificationResults.push({ path: fileDef.path, status: 'MISSING', valid: false });
        integrityPassed = false;
        continue;
      }
      const actualHash = await sha256Hex(actualFile.data);
      const matches = actualHash.toLowerCase() === fileDef.sha256.toLowerCase();
      verificationResults.push({
        path: fileDef.path,
        expectedHash: fileDef.sha256,
        actualHash,
        valid: matches,
        status: matches ? 'VERIFIED' : 'TAMPERED',
      });
      if (!matches) integrityPassed = false;
    }
  } else if (manifest.content_hashes && typeof manifest.content_hashes === 'object') {
    for (const [filePath, expectedVal] of Object.entries(manifest.content_hashes)) {
      const actualFile = entryMap.get(filePath);
      if (!actualFile) {
        verificationResults.push({ path: filePath, status: 'MISSING', valid: false });
        integrityPassed = false;
        continue;
      }
      const actualHash = await sha256Hex(actualFile.data);
      const cleanExpected = expectedVal.replace(/^sha256:/i, '').toLowerCase();
      const matches = actualHash.toLowerCase() === cleanExpected;
      verificationResults.push({
        path: filePath,
        expectedHash: cleanExpected,
        actualHash,
        valid: matches,
        status: matches ? 'VERIFIED' : 'TAMPERED',
      });
      if (!matches) integrityPassed = false;
    }
  }

  const contextMd = entryMap.get('context.md')?.text() || '';
  const schemaYaml = entryMap.get('ontology/schema.yaml')?.text() || '';
  const subgraph = entryMap.get('graph/subgraph.json') ? JSON.parse(entryMap.get('graph/subgraph.json').text()) : null;
  const chunks = entryMap.get('vectors/chunks.json') ? JSON.parse(entryMap.get('vectors/chunks.json').text()) : [];
  const transcript = entryMap.get('conversations/transcript.json')
    ? JSON.parse(entryMap.get('conversations/transcript.json').text())
    : [];

  return {
    manifest,
    integrityPassed,
    verificationResults,
    contextMd,
    schemaYaml,
    subgraph,
    chunks,
    transcript,
    chunksCount: Array.isArray(chunks) ? chunks.length : 0,
    nodesCount: subgraph?.nodes?.length || 0,
    edgesCount: subgraph?.edges?.length || subgraph?.relationships?.length || 0,
    messagesCount: Array.isArray(transcript) ? transcript.length : 0,
    totalFiles: entries.length,
    totalSize: arrayBuffer.byteLength,
  };
}

/**
 * Formats an inspected .uka bundle into a portable Markdown context packet
 * ready to paste or inject into ChatGPT, Claude.ai, Gemini, Claude Code, or Codex.
 */
export function buildLlmContextPacket(inspection, maxChars = 14000) {
  const m = inspection.manifest || {};
  const lines = [
    `<uka_context artifact_id="${m.artifact_id || m.bundle_id || 'unknown'}" domain="${m.domain || 'general'}">`,
    `Title: ${m.title || 'Untitled Knowledge Artifact'}`,
    m.source?.url ? `Source: ${m.source.url}` : '',
    '',
    '### Grounded Context (context.md)',
    inspection.contextMd || '(none)',
  ];

  if (inspection.subgraph?.nodes?.length > 0) {
    lines.push('', '### Knowledge Graph Entities');
    inspection.subgraph.nodes.slice(0, 25).forEach(n => {
      const lbl = Array.isArray(n.labels) ? n.labels.join(':') : (n.label || 'Entity');
      const name = n.properties?.name || n.properties?.title || n.id;
      lines.push(`- [${lbl}] ${name}`);
    });
  }

  if (inspection.schemaYaml) {
    lines.push('', '### Ontology Schema (ontology/schema.yaml)', '```yaml', inspection.schemaYaml.trim(), '```');
  }

  if (Array.isArray(inspection.transcript) && inspection.transcript.length > 0) {
    lines.push('', '### Prior Conversation Excerpt');
    inspection.transcript.slice(-8).forEach(t => {
      lines.push(`- **${t.role || 'user'}:** ${(t.content || '').slice(0, 500)}`);
    });
  }

  lines.push('</uka_context>');
  const full = lines.filter(Boolean).join('\n');
  return full.length > maxChars ? `${full.slice(0, maxChars)}\n... [truncated — inspect full .zip archive for remaining chunks]\n</uka_context>` : full;
}

/**
 * Builds a clean prompt instruction telling CLI/IDE harnesses (Claude Code, Codex, Cursor)
 * how to read the standard files inside an extracted .uka / .zip bundle directory.
 */
export function buildHarnessReadInstruction(bundleFilename) {
  const folderHint = (bundleFilename || 'artifact').replace(/\.(uka|zip)$/i, '');
  return [
    `Inspect the Universal Knowledge Artifact bundle \`${bundleFilename || 'artifact.uka'}\` (standard ZIP container).`,
    `If needed, unzip it into \`./${folderHint}/\` (` + '`unzip -q ' + (bundleFilename || 'artifact.uka') + ' -d ' + folderHint + '`' + `), then read these standard files in order:`,
    `1. \`manifest.json\` — metadata, domain, SHA-256 checksums`,
    `2. \`context.md\` — primary distilled knowledge summary & tables`,
    `3. \`ontology/schema.yaml\` — domain entity & relationship schema`,
    `4. \`graph/subgraph.json\` — extracted Neo4j nodes and relationships`,
    `5. \`vectors/chunks.json\` — chunked evidence segments & citations`,
    `6. \`conversations/transcript.json\` — prior multi-turn dialogue (if present)`,
  ].join('\n');
}

function chunkText(text, chunkSize = 500, overlap = 60) {
  const words = text.split(/\s+/);
  if (words.length <= chunkSize) return [text];
  const chunks = [];
  let i = 0;
  while (i < words.length) {
    const chunkWords = words.slice(i, i + chunkSize);
    chunks.push(chunkWords.join(' '));
    i += chunkSize - overlap;
  }
  return chunks;
}

function sanitizeFilename(title) {
  return title
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '_')
    .replace(/_+/g, '_')
    .slice(0, 50);
}
