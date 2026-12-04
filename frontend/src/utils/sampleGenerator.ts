export interface SamplePreset {
  id: string
  shortLabel: string
  roleLabel: string
  resume: string
  jd: string
}

export const CLASSIC_SAMPLE: SamplePreset = {
  id: 'classic-alex-rivera',
  shortLabel: 'Alex Rivera',
  roleLabel: 'Backend Software Engineer',
  resume: `Alex Rivera
Backend Software Engineer

Summary
Software engineer with 3 years of experience building APIs and data pipelines in py, postgres, and docker.

Experience
Backend Developer — FinTech Solutions (2023–2026)
- Developed and implemented microservices using py, FastAPI, and postgres.
- Automated deployment workflows with docker and k8s orchestration.
- Optimized database queries, reducing p95 API latency by 35%.

Junior Developer — CloudWorks (2022–2023)
- Maintained internal dashboards using React, ts, and js.
- Collaborated with cross-functional teams in Agile sprints.

Skills
py, FastAPI, SQL, postgres, docker, k8s, Git, ts, js, Agile`,
  jd: `Senior Backend Engineer (Python / Cloud)

Required Qualifications:
- 3+ years of production experience with Python and FastAPI.
- Strong proficiency in SQL and PostgreSQL.
- Hands-on experience with Docker and Kubernetes.

Preferred Qualifications:
- Experience with TypeScript, JavaScript, and React for internal tooling.`,
}

interface RoleTrack {
  candidateTitle: string
  jdTitle: string
  summaryFocus: string
  previousRole: string
  bullets: (years: number, company: string, metric: number) => string[]
  prevBullet: string
  skillsLine: string
  requiredBullets: string[]
  preferredBullets: string[]
}

const PERSONAS: string[] = [
  'Priya Nair',
  'Marcus Chen',
  'Elena Novak',
  'Rohan Kulkarni',
  'Sophia Martinez',
  'Daniel Kim',
  'Aisha Patel',
  'Lucas Bennett',
  'Hannah Zhao',
  'Arjun Mehta',
]

const COMPANIES: string[] = [
  'Meridian Analytics',
  'NovaGrid Systems',
  'PulseMetrics',
  'Vanguard Labs',
  'Lattice Data',
  'Veritas Cloud',
  'Kinetix AI',
  'Stratos Compute',
]

const ROLE_TRACKS: RoleTrack[] = [
  {
    candidateTitle: 'Machine Learning & Data Platform Engineer',
    jdTitle: 'Senior Machine Learning Platform Engineer',
    summaryFocus: 'ml systems, nlp pipelines, and py backend services',
    previousRole: 'Data Analyst',
    bullets: (_years, _company, metric) => [
      `Built and developed nlp classification models using py, PyTorch, and scikit-learn, lifting F1 by ${metric}%.`,
      'Deployed inference APIs on gcp using docker and k8s with C++ optimization modules.',
      'Created and designed ETL workflows using sql and postgres.',
    ],
    prevBullet: 'Maintained analytics pipelines with pandas, numpy, and node.',
    skillsLine: 'py, ml, nlp, PyTorch, scikit-learn, C++, gcp, docker, k8s, sql, postgres, ci/cd, node',
    requiredBullets: [
      '3+ years of production experience with Python, Machine Learning, and Natural Language Processing.',
      'Strong proficiency in PyTorch, scikit-learn, C++, and CI/CD.',
      'Hands-on experience deploying services on Google Cloud Platform using Docker, Kubernetes, and PostgreSQL.',
    ],
    preferredBullets: [
      'Experience with Node.js, pandas, and NumPy for analytics pipelines.',
    ],
  },
  {
    candidateTitle: 'Full-Stack Cloud Engineer',
    jdTitle: 'Senior Full-Stack Engineer (React / Node.js)',
    summaryFocus: 'ts web applications, node microservices, and aws infrastructure',
    previousRole: 'Frontend Developer',
    bullets: (_years, _company, metric) => [
      `Developed and implemented customer-facing portals in React, ts, and js, improving LCP by ${metric}%.`,
      'Built and developed GraphQL and REST gateways with node and postgres.',
      'Automated container releases on aws using docker, k8s, and ci/cd workflows.',
    ],
    prevBullet: 'Managed and led UI component migrations using vue and css.',
    skillsLine: 'ts, js, React, vue, node, postgres, Redis, aws, docker, k8s, GraphQL, ci/cd',
    requiredBullets: [
      '3+ years of production experience with TypeScript, JavaScript, React, and Node.js.',
      'Strong proficiency in PostgreSQL, Redis, GraphQL, and REST APIs.',
      'Hands-on experience shipping containerized workloads on AWS with Docker, Kubernetes, and CI/CD.',
    ],
    preferredBullets: [
      'Familiarity with Vue.js component libraries and accessibility standards.',
    ],
  },
  {
    candidateTitle: 'Site Reliability & DevOps Engineer',
    jdTitle: 'Senior Site Reliability Engineer (Cloud & Kubernetes)',
    summaryFocus: 'k8s clusters, ci/cd automation, and linux reliability engineering',
    previousRole: 'Systems Administrator',
    bullets: (_years, _company, metric) => [
      `Managed and led multi-region k8s platform operations on aws and gcp, cutting MTTR by ${metric}%.`,
      'Built and developed automated deployment tooling in py and go.',
      'Created and designed observability pipelines over postgres and linux telemetry.',
    ],
    prevBullet: 'Supported docker build farms and REST service health checks.',
    skillsLine: 'k8s, docker, linux, py, go, aws, gcp, postgres, ci/cd, devops, REST',
    requiredBullets: [
      '3+ years of production experience managing Kubernetes, Docker, and Linux infrastructure.',
      'Strong proficiency in Python, Go, AWS, and Google Cloud Platform.',
      'Hands-on experience with CI/CD automation, DevOps practices, and PostgreSQL.',
    ],
    preferredBullets: [
      'Experience designing resilient REST control planes and telemetry dashboards.',
    ],
  },
  {
    candidateTitle: 'Distributed Backend Systems Engineer',
    jdTitle: 'Senior Distributed Systems Engineer',
    summaryFocus: 'high-throughput go services, rust runtimes, and microservices',
    previousRole: 'Software Engineer',
    bullets: (_years, _company, metric) => [
      `Created and designed low-latency microservices in go, Rust, and C++, reducing tail latency by ${metric}%.`,
      'Developed and implemented event ingestion workers backed by postgres and Redis.',
      'Operated containerized clusters with docker, k8s, and ci/cd checks.',
    ],
    prevBullet: 'Delivered py validation utilities and REST service connectors.',
    skillsLine: 'go, Rust, C++, py, microservices, postgres, Redis, docker, k8s, REST, ci/cd',
    requiredBullets: [
      '3+ years of production experience building Microservices in Go, Rust, or C++.',
      'Strong proficiency in PostgreSQL, Redis, REST APIs, and Python.',
      'Hands-on experience with Docker, Kubernetes, and CI/CD pipelines.',
    ],
    preferredBullets: [
      'Experience tuning distributed locking and cache invalidation strategies.',
    ],
  },
  {
    candidateTitle: 'Data & Analytics Platform Engineer',
    jdTitle: 'Senior Data Platform Engineer',
    summaryFocus: 'py data pipelines, sql modeling, and ml feature stores',
    previousRole: 'Business Intelligence Engineer',
    bullets: (_years, _company, metric) => [
      `Built and developed batch and streaming ETL pipelines using py, pandas, and numpy, cutting runtime by ${metric}%.`,
      'Created and designed dimensional warehouse schemas in sql and postgres.',
      'Deployed scheduled compute jobs on aws using docker, k8s, and ci/cd.',
    ],
    prevBullet: 'Automated ml evaluation reports with Git and sql.',
    skillsLine: 'py, sql, postgres, pandas, numpy, ml, aws, docker, k8s, ci/cd, Git',
    requiredBullets: [
      '3+ years of production experience with Python, SQL, PostgreSQL, pandas, and NumPy.',
      'Strong understanding of Machine Learning workflows and AWS cloud services.',
      'Hands-on experience with Docker, Kubernetes, Git, and CI/CD pipelines.',
    ],
    preferredBullets: [
      'Experience profiling query plans and automating data quality checks.',
    ],
  },
]

const STORAGE_KEY = 'verifiable_ats_sample_history_v1'

export interface PersistedSampleState {
  oldSample: SamplePreset
  currentSample: SamplePreset | null
  generationCount: number
}

function readStorage(): Storage | null {
  try {
    if (typeof window === 'undefined') return null
    const desc = Object.getOwnPropertyDescriptor(window, 'localStorage')
    // Avoid triggering Node's experimental localStorage getter warning when unconfigured
    if (!desc && !('localStorage' in window)) return null
    const ls = window.localStorage
    if (!ls || typeof ls.getItem !== 'function' || typeof ls.setItem !== 'function') {
      return null
    }
    return ls
  } catch {
    return null
  }
}

export function loadSampleHistory(): PersistedSampleState {
  const fallback: PersistedSampleState = {
    oldSample: CLASSIC_SAMPLE,
    currentSample: null,
    generationCount: 0,
  }
  const storage = readStorage()
  if (!storage) return fallback

  try {
    const raw = storage.getItem(STORAGE_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw) as Partial<PersistedSampleState>
    if (
      !parsed ||
      typeof parsed !== 'object' ||
      !parsed.oldSample ||
      typeof parsed.oldSample.resume !== 'string' ||
      typeof parsed.oldSample.jd !== 'string'
    ) {
      return fallback
    }
    return {
      oldSample: parsed.oldSample,
      currentSample:
        parsed.currentSample &&
        typeof parsed.currentSample.resume === 'string' &&
        typeof parsed.currentSample.jd === 'string'
          ? parsed.currentSample
          : null,
      generationCount:
        typeof parsed.generationCount === 'number' && parsed.generationCount >= 0
          ? parsed.generationCount
          : 0,
    }
  } catch {
    return fallback
  }
}

export function saveSampleHistory(state: PersistedSampleState): void {
  const storage = readStorage()
  if (!storage) return
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify(state))
  } catch {
    // ignore storage quota errors
  }
}

export function generateNewSample(
  sequenceIndex: number,
  excludeIds: string[] = [],
): SamplePreset {
  let step = Math.max(0, sequenceIndex)
  // Step forward if an ID collision happens
  for (let attempt = 0; attempt < ROLE_TRACKS.length * PERSONAS.length; attempt++) {
    const track = ROLE_TRACKS[step % ROLE_TRACKS.length]
    const persona =
      PERSONAS[(step + Math.floor(step / ROLE_TRACKS.length)) % PERSONAS.length]
    const companyA =
      COMPANIES[(step * 3 + Math.floor(step / COMPANIES.length)) % COMPANIES.length]
    const companyB = COMPANIES[(step * 3 + 2) % COMPANIES.length]
    const years = 3 + (step % 4)
    const metric = 24 + ((step * 7) % 21)
    const id = `generated-${step}-${persona.toLowerCase().replace(/\s+/g, '-')}`

    if (!excludeIds.includes(id)) {
      const bullets = track.bullets(years, companyA, metric)
      const resume = `${persona}
${track.candidateTitle}

Summary
Engineer with ${years} years of experience in ${track.summaryFocus}.

Experience
${track.candidateTitle} — ${companyA} (2023–2026)
- ${bullets[0]}
- ${bullets[1]}
- ${bullets[2]}

${track.previousRole} — ${companyB} (2020–2023)
- ${track.prevBullet}

Skills
${track.skillsLine}`

      const jd = `${track.jdTitle}

Required Qualifications:
${track.requiredBullets.map(b => `- ${b}`).join('\n')}

Preferred Qualifications:
${track.preferredBullets.map(b => `- ${b}`).join('\n')}`

      return {
        id,
        shortLabel: persona,
        roleLabel: track.candidateTitle,
        resume,
        jd,
      }
    }
    step += 1
  }

  return {
    ...CLASSIC_SAMPLE,
    id: `generated-fallback-${sequenceIndex}`,
  }
}
