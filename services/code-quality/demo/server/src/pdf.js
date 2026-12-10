import PDFDocument from 'pdfkit';

export function buildPdfReport(reportData) {
  return new Promise((resolve, reject) => {
    const doc = new PDFDocument({ margin: 45, size: 'A4' });
    const chunks = [];
    doc.on('data', c => chunks.push(c));
    doc.on('end', () => resolve(Buffer.concat(chunks)));
    doc.on('error', reject);

    const h1 = (text) => {
      doc.moveDown(0.6).fontSize(14).font('Helvetica-Bold').fillColor('#1e293b').text(text);
      doc.moveDown(0.2).fontSize(10).font('Helvetica').fillColor('#334155');
    };

    // Title
    doc.fontSize(20).font('Helvetica-Bold').fillColor('#0f172a')
      .text(`Repository Quality Report: ${reportData.repo_name || 'Unknown'}`);
    doc.fontSize(9).font('Helvetica').fillColor('#64748b')
      .text(`Commit SHA: ${reportData.commit_sha || 'N/A'}  |  Branch: ${reportData.default_branch || 'N/A'}  |  Generated: ${new Date().toISOString()}`);
    doc.moveDown(0.5);

    // Rubric Score
    const rubric = reportData.rubric;
    if (rubric) {
      h1(`Weighted Rubric Score: ${rubric.score_out_of_10} / 10`);
      doc.text('Note: The rubric checks that good practices are visible, not that the code is correct.');
      doc.moveDown(0.3);
      for (const [, cat] of Object.entries(rubric.categories || {})) {
        doc.text(`• ${cat.label} (weight ${cat.weight}%): ${cat.points_earned} / ${cat.points_available} pts (${Math.round(cat.ratio * 100)}%)`);
      }
    }

    // AI / Template Summary
    const exp = reportData.explanations;
    if (exp) {
      h1(`Executive Summary [${exp.source}]`);
      doc.text(exp.summary || 'No summary available.');
    }

    // Failed / Partial Checks
    if (rubric?.checks) {
      const failed = rubric.checks.filter(c => c.status !== 'pass');
      h1(`Checks Needing Attention (${failed.length})`);
      if (failed.length === 0) {
        doc.text('All rubric checks passed.');
      } else {
        for (const c of failed) {
          doc.font('Helvetica-Bold').text(`[${c.status.toUpperCase()}] ${c.id} (${c.points_earned}/${c.points_available} pts)`);
          doc.font('Helvetica').text(`  Evidence: ${c.evidence}`);
          if (c.suggested_fix) {
            doc.text(`  Fix: ${c.suggested_fix}`);
          }
          doc.moveDown(0.2);
        }
      }
    }

    // Language Mix
    if (reportData.languages?.length) {
      h1('Language Mix');
      doc.text(reportData.languages.map(l => `${l.language}: ${l.percent}%`).join('  |  '));
    }

    // Contributors
    if (reportData.contributors?.length) {
      h1(`Top Contributors (${reportData.contributors.length})`);
      for (const ct of reportData.contributors.slice(0, 10)) {
        doc.text(`• ${ct.login}: ${ct.contributions} commits`);
      }
    }

    // Python Code Quality
    h1('Python Code-Level Quality');
    if (reportData.repo_score_percent !== null && reportData.repo_score_percent !== undefined) {
      doc.text(`Score: ${reportData.repo_score_percent}% (Grade ${reportData.grade})  |  Files Analyzed: ${reportData.files_analyzed}  |  Model: ${reportData.model_used}`);
      for (const f of (reportData.files || []).slice(0, 10)) {
        doc.text(`• ${f.path}: ${f.score_percent}% (${f.grade})`);
      }
    } else {
      doc.text('Code-level scoring currently supports Python only (no scoreable Python files found).');
    }

    doc.end();
  });
}
