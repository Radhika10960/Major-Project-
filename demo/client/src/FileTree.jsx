import React, { useState, useMemo } from 'react';
import {
  Folder,
  FolderOpen,
  FileCode,
  FileText,
  File as FileIcon,
  ChevronRight,
  ChevronDown,
  Search,
  ExternalLink
} from 'lucide-react';

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function isSpecialFile(path) {
  const lower = path.toLowerCase();
  const name = lower.split('/').pop();
  return (
    name.startsWith('readme') ||
    name.startsWith('license') ||
    name === '.gitignore' ||
    name === 'security.md' ||
    name === 'requirements.txt' ||
    name === 'pyproject.toml' ||
    name === 'package.json' ||
    lower.includes('.github/workflows/') ||
    /(?:^|\/)(?:tests?|__tests__)(?:\/|$)|(?:\.|_)(?:test|spec)\./.test(lower)
  );
}

function buildTree(fileTree) {
  const root = { name: '', path: '', type: 'folder', children: {}, size: 0, fileCount: 0 };
  for (const item of fileTree) {
    const parts = item.path.split('/');
    let curr = root;
    curr.size += item.size || 0;
    curr.fileCount += 1;
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      const isFile = i === parts.length - 1;
      const subPath = parts.slice(0, i + 1).join('/');
      if (!curr.children[part]) {
        curr.children[part] = isFile
          ? { name: part, path: subPath, type: 'file', size: item.size || 0 }
          : { name: part, path: subPath, type: 'folder', children: {}, size: 0, fileCount: 0 };
      }
      curr = curr.children[part];
      if (!isFile) {
        curr.size += item.size || 0;
        curr.fileCount += 1;
      }
    }
  }
  return root;
}

function sortNodes(childrenObj) {
  return Object.values(childrenObj).sort((a, b) => {
    if (a.type !== b.type) return a.type === 'folder' ? -1 : 1;
    return a.name.localeCompare(b.name);
  });
}

export default function FileTree({ fileTree = [], scoredFiles = [], skippedFiles = [], repoName, branch = 'main' }) {
  const [search, setSearch] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const [openFolders, setOpenFolders] = useState(() => {
    const init = {};
    for (const item of fileTree) {
      const first = item.path.split('/')[0];
      if (item.path.includes('/')) init[first] = true;
    }
    return init;
  });

  const scoredMap = useMemo(() => {
    const m = {};
    for (const f of scoredFiles) m[f.path] = f;
    return m;
  }, [scoredFiles]);

  const skippedMap = useMemo(() => {
    const m = {};
    for (const s of skippedFiles) m[s.path] = s.reason;
    return m;
  }, [skippedFiles]);

  const filteredTree = useMemo(() => {
    if (!search.trim()) return fileTree;
    const q = search.toLowerCase();
    return fileTree.filter(f => f.path.toLowerCase().includes(q));
  }, [fileTree, search]);

  const root = useMemo(() => buildTree(filteredTree), [filteredTree]);

  const expandAll = () => {
    const next = {};
    for (const item of filteredTree) {
      const parts = item.path.split('/');
      for (let i = 1; i < parts.length; i++) {
        next[parts.slice(0, i).join('/')] = true;
      }
    }
    setOpenFolders(next);
  };

  const collapseAll = () => setOpenFolders({});

  const toggleFolder = (path) => {
    setOpenFolders(prev => ({ ...prev, [path]: !prev[path] }));
  };

  const renderNode = (node, depth = 0) => {
    if (node.type === 'folder') {
      const isOpen = search.trim() ? true : Boolean(openFolders[node.path]);
      const children = sortNodes(node.children);
      return (
        <div key={node.path}>
          <div
            className="tree-row tree-folder"
            style={{ paddingLeft: `${depth * 18 + 8}px` }}
            tabIndex={0}
            role="button"
            onClick={() => toggleFolder(node.path)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleFolder(node.path); }
            }}
          >
            <span className="tree-left">
              {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              {isOpen ? <FolderOpen size={15} color="#60a5fa" /> : <Folder size={15} color="#60a5fa" />}
              <span className="tree-name">{node.name}</span>
            </span>
            <span className="tree-meta">{node.fileCount} files · {formatBytes(node.size)}</span>
          </div>
          {isOpen && (
            <div className="tree-branch" style={{ marginLeft: `${depth * 18 + 15}px` }}>
              {children.map(ch => renderNode(ch, depth + 1))}
            </div>
          )}
        </div>
      );
    }

    const scored = scoredMap[node.path];
    const skipReason = skippedMap[node.path];
    const special = isSpecialFile(node.path);
    const isPy = node.path.endsWith('.py');
    const isSelected = selectedFile?.path === node.path;

    return (
      <div
        key={node.path}
        className={`tree-row tree-file ${isSelected ? 'selected' : ''} ${special ? 'special-file' : ''}`}
        style={{ paddingLeft: `${depth * 18 + 8}px` }}
        tabIndex={0}
        role="button"
        onClick={() => setSelectedFile(node)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelectedFile(node); }
        }}
      >
        <span className="tree-left">
          {isPy ? <FileCode size={14} color="#38bdf8" /> : special ? <FileText size={14} color="#f59e0b" /> : <FileIcon size={14} color="#94a3b8" />}
          <span className="tree-name">{node.name}</span>
          {special && <span className="badge" style={{ fontSize: '10px', padding: '1px 5px' }}>key</span>}
        </span>
        <span className="tree-meta">
          <span>{formatBytes(node.size)}</span>
          {scored ? (
            <span className={`grade-label grade-${scored.grade}`} style={{ fontSize: '11px', marginLeft: '8px' }}>
              {scored.score_percent}% ({scored.grade})
            </span>
          ) : skipReason ? (
            <span className="badge" style={{ fontSize: '10px', marginLeft: '8px' }}>{skipReason}</span>
          ) : null}
        </span>
      </div>
    );
  };

  const selectedScored = selectedFile ? scoredMap[selectedFile.path] : null;
  const selectedSkip = selectedFile ? skippedMap[selectedFile.path] : null;

  return (
    <div className="tree-layout">
      <div className="card tree-panel">
        <div className="tree-toolbar">
          <div className="tree-search">
            <Search size={14} color="#94a3b8" />
            <input
              type="text"
              placeholder="Filter files..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button type="button" className="secondary small-btn" onClick={expandAll}>Expand all</button>
            <button type="button" className="secondary small-btn" onClick={collapseAll}>Collapse all</button>
          </div>
        </div>

        <div className="tree-scroll">
          {sortNodes(root.children).map(node => renderNode(node, 0))}
          {filteredTree.length === 0 && (
            <p style={{ color: '#94a3b8', padding: '16px', textAlign: 'center', fontSize: '13px' }}>
              No files match "{search}".
            </p>
          )}
        </div>
      </div>

      {/* Side Panel */}
      <div className="card tree-side">
        {!selectedFile ? (
          <div style={{ color: '#94a3b8', fontSize: '13px', padding: '12px 0' }}>
            Click any file in the tree to inspect its GitHub link, size, and quality details.
          </div>
        ) : (
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px', marginBottom: '12px' }}>
              <div style={{ fontFamily: 'monospace', fontSize: '13px', fontWeight: 700, wordBreak: 'break-all' }}>
                {selectedFile.path}
              </div>
              <a
                href={`https://github.com/${repoName}/blob/${branch}/${selectedFile.path}`}
                target="_blank"
                rel="noreferrer"
                className="badge"
                style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
              >
                GitHub <ExternalLink size={11} />
              </a>
            </div>
            <div className="facts-grid" style={{ marginBottom: '12px' }}>
              <div className="fact-item">
                <span className="fact-label">Size</span>
                <strong>{formatBytes(selectedFile.size)}</strong>
              </div>
              <div className="fact-item">
                <span className="fact-label">Status</span>
                <strong>{selectedScored ? `${selectedScored.score_percent}% (${selectedScored.grade})` : (selectedSkip || 'Not scored')}</strong>
              </div>
            </div>

            {selectedScored && (
              <div>
                {selectedScored.reasons?.length > 0 && (
                  <div style={{ marginBottom: '10px' }}>
                    <div style={{ fontSize: '12px', fontWeight: 700, color: '#f87171', marginBottom: '4px' }}>Issues:</div>
                    {selectedScored.reasons.map((r, i) => <div key={i} className="reason-tag">{r}</div>)}
                  </div>
                )}
                {selectedScored.structure_warnings?.length > 0 && (
                  <div style={{ marginBottom: '10px' }}>
                    <div style={{ fontSize: '12px', fontWeight: 700, color: '#f59e0b', marginBottom: '4px' }}>
                      Structure Warnings (does not affect score):
                    </div>
                    {selectedScored.structure_warnings.map((w, i) => (
                      <div key={i} className="warn-tag">{w}</div>
                    ))}
                  </div>
                )}
                {selectedScored.reviewer_facts?.norms && (
                  <div>
                    <div style={{ fontSize: '12px', fontWeight: 700, color: '#818cf8', marginBottom: '4px' }}>Learned Norms (p10–p90):</div>
                    <div className="facts-grid">
                      <div className="fact-item">
                        <span className="fact-label">LOC</span>
                        <strong>{selectedScored.reviewer_facts.norms.loc_norm?.p10}–{selectedScored.reviewer_facts.norms.loc_norm?.p90}</strong>
                      </div>
                      <div className="fact-item">
                        <span className="fact-label">Comments</span>
                        <strong>{(selectedScored.reviewer_facts.norms.comment_ratio_norm?.p10 * 100).toFixed(1)}%–{(selectedScored.reviewer_facts.norms.comment_ratio_norm?.p90 * 100).toFixed(1)}%</strong>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
