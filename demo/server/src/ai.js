/**
 * Generative AI explanation layer (explains only — never modifies scores).
 *
 * Input: ONLY structured check results (check ids, status, masked evidence).
 * Output: { source: "AI-generated" | "Template (no AI)", summary, prioritised_fixes, check_explanations }
 */

export function buildTemplateExplanations(rubricResult) {
  const { score_out_of_10, categories, checks } = rubricResult;
  const failedOrPartial = checks
    .filter(c => c.status !== 'pass')
    .map(c => {
      const catWeight = categories[c.category]?.weight || 1;
      const pointsLost = c.points_available - c.points_earned;
      return {
        id: c.id,
        category: c.category,
        status: c.status,
        priority_score: Number((pointsLost * catWeight).toFixed(2)),
        explanation: `[${c.id}] ${c.evidence} ${c.suggested_fix || ''}`.trim()
      };
    })
    .sort((a, b) => b.priority_score - a.priority_score);

  const weakestCats = Object.entries(categories)
    .sort((a, b) => a[1].ratio - b[1].ratio)
    .slice(0, 2)
    .map(([, v]) => `${v.label} (${Math.round(v.ratio * 100)}%)`);

  const summary = failedOrPartial.length === 0
    ? `Repository scored ${score_out_of_10}/10 across all five rubric categories with no failing checks.`
    : `Repository scored ${score_out_of_10}/10. Weakest areas: ${weakestCats.join(', ')}. ${failedOrPartial.length} check(s) need attention, led by ${failedOrPartial[0].id}.`;

  const check_explanations = {};
  for (const item of failedOrPartial) {
    check_explanations[item.id] = item.explanation;
  }

  return {
    source: 'Template (no AI)',
    provider: null,
    model: null,
    summary,
    prioritised_fixes: failedOrPartial.slice(0, 8),
    check_explanations
  };
}

export async function generateExplanations(rubricResult, options = {}) {
  const apiKey = options.apiKey ?? process.env.AI_API_KEY ?? '';
  const provider = options.provider ?? process.env.AI_PROVIDER ?? 'openai';
  const model = options.model ?? process.env.AI_MODEL ?? 'gpt-4o-mini';

  if (!apiKey) {
    return buildTemplateExplanations(rubricResult);
  }

  // Only pass structured check results (no secrets, no raw code)
  const structuredChecks = rubricResult.checks.map(c => ({
    id: c.id,
    category: c.category,
    status: c.status,
    points_earned: c.points_earned,
    points_available: c.points_available,
    evidence: c.evidence
  }));

  const prompt = [
    'You are a code-review assistant. Explain the following deterministic repository rubric results in plain language.',
    'Do NOT invent scores or change numbers. Reference check ids (e.g. doc_install) in every explanation.',
    'Return strict JSON with keys: summary (string), check_explanations (object mapping check id -> string).',
    JSON.stringify({ score_out_of_10: rubricResult.score_out_of_10, checks: structuredChecks })
  ].join('\n');

  try {
    const fetchFn = options.fetchFn || globalThis.fetch;
    const endpoint = provider === 'openai'
      ? 'https://api.openai.com/v1/chat/completions'
      : options.endpoint || 'https://api.openai.com/v1/chat/completions';

    const res = await fetchFn(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${apiKey}`
      },
      body: JSON.stringify({
        model,
        messages: [{ role: 'user', content: prompt }],
        temperature: 0.2
      })
    });

    if (!res.ok) {
      throw new Error(`AI provider returned ${res.status}`);
    }
    const data = await res.json();
    const content = data.choices?.[0]?.message?.content || '';
    const parsed = JSON.parse(content);
    const template = buildTemplateExplanations(rubricResult);

    return {
      source: 'AI-generated',
      provider,
      model,
      summary: parsed.summary || template.summary,
      prioritised_fixes: template.prioritised_fixes,
      check_explanations: { ...template.check_explanations, ...(parsed.check_explanations || {}) }
    };
  } catch {
    return buildTemplateExplanations(rubricResult);
  }
}
