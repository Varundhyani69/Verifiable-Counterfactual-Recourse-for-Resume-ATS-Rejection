import type { CandidateFactResponse } from '../types/candidate'
import type { JobRequirementItem } from '../types/resume'

const SKILL_ALIASES: Record<string, string[]> = {
  Python: ['py', 'python'],
  JavaScript: ['js', 'javascript'],
  TypeScript: ['ts', 'typescript'],
  PostgreSQL: ['postgres', 'postgresql', 'psql'],
  Kubernetes: ['k8s', 'kubernetes'],
  Docker: ['docker'],
  FastAPI: ['fastapi'],
  React: ['react', 'reactjs'],
  SQL: ['sql'],
  Git: ['git', 'github', 'gitlab'],
  AWS: ['aws', 'amazon web services'],
  GCP: ['gcp', 'google cloud'],
  'CI/CD': ['ci/cd', 'cicd', 'github actions', 'jenkins'],
  'Node.js': ['node', 'nodejs', 'node.js'],
  'Machine Learning': ['ml', 'machine learning'],
  TensorFlow: ['tf', 'tensorflow'],
  PyTorch: ['torch', 'pytorch'],
}

const SECTION_NOISE = new Set([
  'summary',
  'experience',
  'skills',
  'education',
  'projects',
  'certifications',
  'achievements',
  'work history',
])

export interface FactGuidance {
  explanation: string
  recommendation: string
  impactLabel: string
  impactTone: 'high' | 'ready' | 'caution' | 'excluded' | 'neutral'
  matchedSkills: string[]
  shorthandHints: string[]
}

export interface EvidenceBankSummary {
  headline: string
  actionSteps: string[]
  coveredJdSkills: string[]
  needsConfirmJdSkills: string[]
  missingJdSkills: string[]
  highPriorityCount: number
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function containsTerm(textLower: string, termLower: string): boolean {
  const escaped = escapeRegExp(termLower)
  const pattern = new RegExp(`(?:^|[^a-z0-9])${escaped}(?:$|[^a-z0-9])`)
  return pattern.test(textLower)
}

function isLowSignalFragment(fact: CandidateFactResponse): boolean {
  const trimmed = fact.claim_text.trim()
  if (!trimmed) return true
  const lower = trimmed.toLowerCase()
  if (SECTION_NOISE.has(lower)) return true
  if (/^\d{4}\s*[–—-]\s*(\d{4}|present|current)$/i.test(trimmed)) return true
  if (/^\d+\+?\s*(years?|yrs?)$/i.test(trimmed)) return true
  return false
}

function extractFactSignals(
  fact: CandidateFactResponse,
  requirements: JobRequirementItem[],
): { matchedSkills: string[]; shorthandHints: string[]; isRequiredMatch: boolean } {
  const textLower = fact.claim_text.toLowerCase()
  const metaSkillsRaw = Array.isArray(fact.metadata?.skills) ? fact.metadata.skills : []
  const metaSkills = metaSkillsRaw.filter((s): s is string => typeof s === 'string')

  const jdSkillMap = new Map<string, boolean>()
  for (const req of requirements) {
    const isReq = req.importance === 'required'
    for (const skill of req.normalized_skills) {
      jdSkillMap.set(skill, Boolean(jdSkillMap.get(skill)) || isReq)
    }
  }

  const matchedSkills: string[] = []
  const shorthandHints: string[] = []
  let isRequiredMatch = false

  for (const [canonical, aliases] of Object.entries(SKILL_ALIASES)) {
    const inJd = jdSkillMap.has(canonical)
    const matchedMeta = metaSkills.some(s => s.toLowerCase() === canonical.toLowerCase())
    const matchedAlias = aliases.find(alias => containsTerm(textLower, alias))

    if (matchedAlias && matchedAlias !== canonical.toLowerCase()) {
      shorthandHints.push(`${matchedAlias} -> ${canonical}`)
    }
    if (inJd && (matchedMeta || Boolean(matchedAlias))) {
      matchedSkills.push(canonical)
      if (jdSkillMap.get(canonical)) isRequiredMatch = true
    }
  }

  for (const [jdSkill, requiredFlag] of jdSkillMap.entries()) {
    if (matchedSkills.includes(jdSkill)) continue
    if (
      metaSkills.some(s => s.toLowerCase() === jdSkill.toLowerCase()) ||
      containsTerm(textLower, jdSkill.toLowerCase())
    ) {
      matchedSkills.push(jdSkill)
      if (requiredFlag) isRequiredMatch = true
    }
  }

  return { matchedSkills, shorthandHints, isRequiredMatch }
}

export function getFactGuidance(
  fact: CandidateFactResponse,
  requirements: JobRequirementItem[],
): FactGuidance {
  const { matchedSkills, shorthandHints, isRequiredMatch } = extractFactSignals(fact, requirements)
  const lowSignal = isLowSignalFragment(fact)
  const status = fact.verification_status

  if (status === 'Unsupported') {
    return {
      explanation:
        'Excluded from counterfactual recourse — the optimizer will never use this claim to support resume edits.',
      recommendation:
        'Keep as Unsupported if inaccurate, or change status to Supported if it genuinely belongs on your resume.',
      impactLabel: 'Excluded from edits',
      impactTone: 'excluded',
      matchedSkills,
      shorthandHints,
    }
  }

  if (status === 'Supported') {
    const jdNote =
      matchedSkills.length > 0
        ? `Directly supports JD skill${matchedSkills.length > 1 ? 's' : ''}: ${matchedSkills.join(', ')}.`
        : 'Verified claim available to ground counterfactual edits.'
    const actionNote =
      shorthandHints.length > 0
        ? `Ready — the optimizer can safely normalize shorthand (${shorthandHints.join(', ')}) to match JD wording.`
        : 'No further action needed — ready for ATS scoring and recourse.'
    return {
      explanation: jdNote,
      recommendation: actionNote,
      impactLabel: matchedSkills.length > 0 ? 'Verified JD match' : 'Verified anchor',
      impactTone: 'ready',
      matchedSkills,
      shorthandHints,
    }
  }

  if (status === 'Partially Supported') {
    return {
      explanation:
        matchedSkills.length > 0
          ? `Usable with caution for JD skill(s): ${matchedSkills.join(', ')}. Edits grounded here may require user confirmation.`
          : 'Usable with caution — claims here remain tentative until confirmed.',
      recommendation:
        'Edit the text so every detail is strictly accurate, then change status to Supported.',
      impactLabel: 'Needs tightening',
      impactTone: 'caution',
      matchedSkills,
      shorthandHints,
    }
  }

  if (matchedSkills.length > 0 || shorthandHints.length > 0) {
    const reqType = isRequiredMatch ? 'required JD skill(s)' : 'target JD skill(s)'
    const parts: string[] = []
    if (matchedSkills.length > 0) parts.push(`Matches ${reqType}: ${matchedSkills.join(', ')}.`)
    if (shorthandHints.length > 0) parts.push(`Uses shorthand (${shorthandHints.join(', ')}).`)
    return {
      explanation: parts.join(' '),
      recommendation:
        'Click "Confirm Supported" if accurate so counterfactual edits can safely normalize terminology or highlight this evidence.',
      impactLabel: isRequiredMatch ? 'High-value JD match' : 'JD match',
      impactTone: 'high',
      matchedSkills,
      shorthandHints,
    }
  }

  if (lowSignal) {
    return {
      explanation: `Extracted ${fact.claim_type} timeline/heading fragment with low ATS keyword impact.`,
      recommendation:
        'Leave as-is or click "Mark Unsupported" so recourse focuses on substantive skills and projects.',
      impactLabel: 'Low-signal fragment',
      impactTone: 'neutral',
      matchedSkills,
      shorthandHints,
    }
  }

  if (
    fact.claim_type === 'achievement' ||
    fact.claim_type === 'responsibility' ||
    fact.claim_type === 'project'
  ) {
    return {
      explanation: `Concrete ${fact.claim_type} evidence extracted from your resume.`,
      recommendation:
        'Confirm Supported if the wording and metrics are accurate, or refine the text before continuing.',
      impactLabel: 'Core experience',
      impactTone: 'neutral',
      matchedSkills,
      shorthandHints,
    }
  }

  return {
    explanation: `Auto-extracted ${fact.claim_type} claim awaiting review.`,
    recommendation:
      'Confirm Supported if accurate, refine wording if incomplete, or mark Unsupported if extracted in error.',
    impactLabel: 'Awaiting review',
    impactTone: 'neutral',
    matchedSkills,
    shorthandHints,
  }
}

export function buildEvidenceBankSummary(
  facts: CandidateFactResponse[],
  requirements: JobRequirementItem[],
): EvidenceBankSummary {
  const allJdSkills = Array.from(
    new Set(requirements.flatMap(r => r.normalized_skills)),
  )

  const supportedSkills = new Set<string>()
  const unconfirmedMatchedSkills = new Set<string>()
  let highPriorityCount = 0

  for (const fact of facts) {
    if (fact.verification_status === 'Unsupported') continue
    const { matchedSkills, shorthandHints } = extractFactSignals(fact, requirements)
    if (fact.verification_status === 'Supported') {
      matchedSkills.forEach(s => supportedSkills.add(s))
    } else {
      if (fact.verification_status === 'Needs Confirmation' && (matchedSkills.length > 0 || shorthandHints.length > 0)) {
        highPriorityCount += 1
      }
      matchedSkills.forEach(s => unconfirmedMatchedSkills.add(s))
    }
  }

  const coveredJdSkills = allJdSkills.filter(s => supportedSkills.has(s))
  const needsConfirmJdSkills = allJdSkills.filter(
    s => !supportedSkills.has(s) && unconfirmedMatchedSkills.has(s),
  )
  const missingJdSkills = allJdSkills.filter(
    s => !supportedSkills.has(s) && !unconfirmedMatchedSkills.has(s),
  )

  const actionSteps: string[] = []
  if (highPriorityCount > 0) {
    actionSteps.push(
      `Confirm the ${highPriorityCount} highlighted JD-matching fact${highPriorityCount > 1 ? 's' : ''} below if accurate to unlock stronger terminology and skill-surfacing edits.`,
    )
  } else if (facts.some(f => f.verification_status === 'Needs Confirmation')) {
    actionSteps.push(
      'Review auto-extracted claims below: mark accurate skills/projects as Supported and discard any extraction noise as Unsupported.',
    )
  } else {
    actionSteps.push(
      'Your verified facts are ready — proceed to ATS Analysis to score alignment against the Job Description.',
    )
  }

  if (missingJdSkills.length > 0) {
    actionSteps.push(
      `Not detected in your resume (${missingJdSkills.join(', ')}): the engine will NOT invent missing skills, so refine an existing fact only if it reflects real experience you omitted.`,
    )
  }

  const headline =
    allJdSkills.length > 0
      ? `What to do here (${coveredJdSkills.length}/${allJdSkills.length} JD skills confirmed)`
      : 'What to do in the Evidence Bank'

  return {
    headline,
    actionSteps,
    coveredJdSkills,
    needsConfirmJdSkills,
    missingJdSkills,
    highPriorityCount,
  }
}
