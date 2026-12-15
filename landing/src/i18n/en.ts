/**
 * English copy — the reference dictionary. Its shape is the `Dictionary` type
 * every other language must satisfy.
 *
 * Copy rule: describe only what the product actually does today. Numbers that
 * appear in illustrations are sample data and are labelled as such.
 */

/** One part of a legal page: a heading, an optional paragraph, then an optional list. */
export type LegalSection = { title: string; text?: string; items?: string[] };

/** A legal page: its title, a short lead and its sections. */
export type LegalDocument = { title: string; lead: string; sections: LegalSection[] };

// The legal pages describe the free demo, so they say only what the demo
// really does. Replace them with the full documents before a real launch.
const privacy: LegalDocument = {
  title: "Privacy Policy",
  lead: "YolLab is running as a free demo. This page explains in plain words what data the demo collects, why, and who else receives it. Please use test data, not real personal information.",
  sections: [
    {
      title: "What we collect",
      items: [
        "Account: your name, email, company name and password (stored only as a one-way hash), plus a profile photo and a linked Telegram account if you add them.",
        "Candidates: name, email, phone number, the CV file and its text, GitHub and LinkedIn links, and answers to an application form.",
        "A CV that an HR user uploads for a candidate, and the emails to candidates about their application (CV uploaded, application status, interviews).",
        "Contact form: your name, email and message.",
        "Technical data: IP address, browser type and error reports, used to keep the service secure and to fix faults.",
      ],
    },
    {
      title: "Why we use it",
      text: "Only to run the demo: to compare a CV with a job, show the result to the hiring team, send notifications, keep the service secure and reply to your messages. We do not sell your data, show ads or use tracking analytics.",
    },
    {
      title: "Who else receives it",
      text: "The services below receive part of the data. They may be located outside Uzbekistan.",
      items: [
        "AI service (OpenRouter and the model provider it routes to): the CV text and the job description, for the analysis. If an HR user connects their own AI key, the data goes to that provider instead.",
        "Email delivery service (Resend): the recipient's address and the text of the email.",
        "Telegram: notifications, only if you link your account.",
        "Error monitoring service: technical error reports, with passwords and tokens removed.",
      ],
    },
    {
      title: "Please use test data",
      text: "The demo may use free AI models, and their providers may keep the text sent to them under their own rules. So do not upload real CVs, passport or health details, or any other real personal data.",
    },
    {
      title: "How long we keep it",
      text: "Data is kept while the demo runs. A candidate's application and CV are deleted automatically 6 months after the last activity on them, unless the candidate was hired; stored CVs are encrypted. It may be wiped at any time and is deleted when the demo ends. Backup copies can keep it for up to 3 months before they are overwritten.",
    },
    {
      title: "Your rights",
      items: [
        "See and correct your profile details in your account settings.",
        "Ask us through the contact form to delete your account and data.",
        "Stop emails to candidates with the unsubscribe link in each email.",
        "Unlink your Telegram account at any time.",
      ],
    },
    {
      title: "Browser storage",
      text: "We do not use cookies. Your browser keeps only what the site needs to work: your sign-in session and your language and theme choice.",
    },
    {
      title: "Changes",
      text: "This policy covers the demo. Before a full launch it will be replaced by a complete document. The date of the latest change is shown at the top of this page.",
    },
  ],
};

const terms: LegalDocument = {
  title: "Terms of Service",
  lead: "These terms apply to the free demo of YolLab. By creating an account or sending an application, you accept them. The demo is for trying the product, not for real hiring yet.",
  sections: [
    {
      title: "Demo version",
      text: "The demo is free and takes no payments. Features, limits and design may change or be removed without notice.",
    },
    {
      title: "Your account",
      text: "Give accurate details, keep your password secret, and tell us if you think someone else has used your account. You are responsible for what is done through it.",
    },
    {
      title: "Data may be wiped",
      text: "Demo data may be deleted at any time without notice, and there is no guarantee that it can be restored. Do not keep anything important only here.",
    },
    {
      title: "Candidates' data",
      text: "Upload a CV or a candidate's details only if you have the right to, and prefer test CVs. Do not upload passport numbers, health details or other sensitive data.",
    },
    {
      title: "AI results",
      text: "AI scores and summaries are suggestions and can be wrong. A person always makes the hiring decision, and AI results must not be used to discriminate against anyone.",
    },
    {
      title: "Not allowed",
      items: [
        "Sending spam or unlawful content.",
        "Trying to break into or overload the service, or to get around its limits.",
        "Sending mass automated requests or copying the service.",
        "Uploading someone else's data without their permission.",
      ],
    },
    {
      title: "No warranty",
      text: "The demo is provided as it is, with no promise that it will work without breaks or errors. As far as the law allows, we are not liable for losses that come from using it.",
    },
    {
      title: "Blocking and ending the demo",
      text: "We may block an account that breaks these terms, and we may stop the demo at any time.",
    },
    {
      title: "Ownership",
      text: "The YolLab name, design and code belong to YolLab. The data you add stays yours.",
    },
    {
      title: "Changes and governing law",
      text: "These terms may be updated. The date of the latest change is shown at the top of this page. The laws of the Republic of Uzbekistan apply to these terms.",
    },
  ],
};

export const en = {
  meta: {
    title: "YolLab — AI-assisted hiring for companies and candidates",
    description: "A hiring platform for both sides: companies publish vacancies, analyze resumes and manage interviews; candidates apply, track their progress and understand how their resume fits the role.",
  },
  common: {
    appName: "YolLab",
    sampleData: "Sample data for illustration",
    skipToContent: "Skip to content",
  },
  nav: {
    label: "Main",
    features: "Features",
    howItWorks: "How it works",
    solutions: "Solutions",
    faq: "FAQ",
    contact: "Contact",
    login: "Log in",
    getStarted: "Get started",
    openWorkspace: "Open workspace",
    openMenu: "Open menu",
    closeMenu: "Close menu",
    language: "Language",
    switchToLight: "Switch to light theme",
    switchToDark: "Switch to dark theme",
    home: "YolLab home",
    forCompanies: "For companies",
    videoGuide: "Videos",
    forCandidates: "For candidates",
    candidatePortal: "Candidate portal",
  },
  hero: {
    eyebrow: "AI-powered hiring platform for companies and candidates",
    titleLead: "Smarter hiring.",
    titleTail: "A clearer candidate experience.",
    subtitle: "AI-assisted hiring for companies — and a transparent application experience for candidates. Publish vacancies and manage every candidate in one place, while applicants can see where their application stands.",
    primaryCta: "I'm hiring",
    secondaryCta: "I'm looking for a job",
    note: "Companies get a hiring workspace; candidates get a personal portal.",
    mockupLabel:
      "Illustrative preview of the YolLab dashboard showing jobs, applications, candidates and interviews with sample data.",
    trackApplication: "Already applied? Track your application",
  },
  mockup: {
    nav: ["Dashboard", "Jobs", "Applications", "Candidates", "Interviews", "Analytics"],
    title: "Overview",
    subtitle: "Recruitment activity",
    newJob: "New job",
    kpis: ["Active jobs", "Applications", "Candidates", "Interviews"],
    chartTitle: "Applications per week",
    listTitle: "Recent candidates",
    match: "match",
    candidates: [
      { name: "Aziza K.", role: "Python Developer", status: "Interview" },
      { name: "Timur R.", role: "Data Analyst", status: "Reviewing" },
      { name: "Laylo S.", role: "HR Specialist", status: "New" },
    ],
  },
  features: {
    eyebrow: "For companies",
    title: "Everything your hiring workflow needs, in one place",
    subtitle:
      "From the first vacancy to the final decision, YolLab keeps the work structured so your team can focus on people, not paperwork.",
    items: [
      {
        title: "Resume analysis",
        text: "Compare each resume with the job's requirements and see a match score, matched skills and missing skills at a glance.",
      },
      {
        title: "Job management",
        text: "Create vacancies with company, position, required skills and experience — or let AI extract requirements from a job description file.",
      },
      {
        title: "Shareable application forms",
        text: "Build an application form for each job and share a public link. Candidates apply and upload their resume without an account.",
      },
      {
        title: "Candidate management",
        text: "Keep every applicant, resume and note organized in one searchable list instead of scattered inboxes and spreadsheets.",
      },
      {
        title: "Hiring workflow",
        text: "Track each candidate's hiring status and schedule interviews, so everyone knows where every application stands.",
      },
      {
        title: "Analytics",
        text: "Follow recruitment activity through dashboards for jobs, candidates, applications and interviews.",
      },
    ],
  },
  candidates: {
    eyebrow: "For candidates",
    title: "Apply once. Always know where you stand.",
    subtitle: "Create a free candidate account, apply through a company's application link and follow every application from your own portal.",
    points: [
      {
        title: "Apply to opportunities",
        text: "Submit your details and resume through the company's application form — signed in, so it lands in your portal.",
      },
      {
        title: "Track status and progress",
        text: "See each step of your application, from submission to the final decision, with real dates.",
      },
      {
        title: "Understand your resume fit",
        text: "See which skills from the job your resume already shows and which ones to strengthen.",
      },
      {
        title: "View your interviews",
        text: "Date, time, duration and the meeting link, as soon as an interview is scheduled.",
      },
    ],
    note: "AI assists the hiring team; it does not make hiring decisions. Candidates see their progress and resume fit — not internal recruiter notes, and not a guaranteed explanation of every decision.",
    primary: "Create candidate account",
    secondary: "Sign in to candidate portal",
    sample: {
      label: "Illustration of an application timeline in the Candidate Portal with sample data.",
      role: "Python Backend Developer",
      company: "Sample Company",
      status: "Under HR review",
      steps: [
        {
          title: "Application submitted",
          meta: "Sep 28",
        },
        {
          title: "Resume reviewed",
          meta: "Sep 28",
        },
        {
          title: "HR review",
          meta: "In progress",
        },
        {
          title: "Interview",
          meta: "Not scheduled",
        },
        {
          title: "Final decision",
          meta: "Pending",
        },
      ],
      matchLabel: "Resume compatibility",
      match: "78%",
    },
  },
  how: {
    eyebrow: "How it works",
    title: "From vacancy to decision in four steps",
    subtitle: "No setup projects, no training sessions. Create an account and start with your first job.",
    steps: [
      { title: "Create a job", text: "Define the position, required skills and experience level." },
      { title: "Collect applications", text: "Share the job's application link. Candidates submit their details and resume." },
      { title: "Analyze candidates", text: "Resumes are evaluated against the job's requirements with a clear match breakdown." },
      { title: "Move through hiring", text: "Review candidates, schedule interviews and update hiring status." },
    ],
    note: "YolLab supports your decisions — it never makes them for you. Your team stays in control at every step.",
  },
  videoGuide: {
    eyebrow: "Video tour",
    title: "See the HR workspace in action",
    subtitle: "From a new vacancy to the hiring decision, in the real product. Pick a chapter and the video jumps right there.",
    chaptersLabel: "Video chapters",
    play: "Watch the tour",
    soundOn: "Turn on sound",
    loadError: "The video didn't load.",
    retry: "Try again",
    note: "The company, candidates and numbers in the video are made-up sample data.",
    chapters: [
      { title: "Dashboard", text: "Applications, interviews and notifications at a glance" },
      { title: "Create a job with AI", text: "Vacancy, application form and link from one file" },
      { title: "Applications", text: "One-click screening and CV upload" },
      { title: "AI resume analysis", text: "Match score, skills, strengths and risks" },
      { title: "Candidates", text: "Decision, interviews, GitHub and LinkedIn in one place" },
      { title: "Interviews", text: "Scheduling and Telegram reminders" },
      { title: "Analytics", text: "Hiring funnel and AI score distribution" },
      { title: "Settings", text: "Light/dark theme, 4 languages, your AI key, Telegram bot" },
    ],
  },
  analysis: {
    eyebrow: "Resume analysis",
    title: "See how well a candidate fits before you open the resume",
    subtitle:
      "YolLab reads the resume, compares it with the skills the job requires and gives your team a structured starting point for review.",
    points: [
      { title: "Match score", text: "A percentage that shows how closely the resume aligns with the job." },
      { title: "Matched and missing skills", text: "See exactly which requirements are covered and which are not." },
      { title: "Summary and recommendation", text: "A short written assessment to speed up screening — you make the final call." },
    ],
    card: {
      label: "Resume analysis",
      candidate: "Candidate",
      name: "Aziza K.",
      role: "Python Developer",
      match: "Match",
      matched: "Matched skills",
      missing: "Missing skills",
      summaryLabel: "Summary",
      summary: "Strong alignment with the required backend skills. Containerization experience is not mentioned.",
      recommendationLabel: "Recommendation",
      recommendation: "Hire",
    },
  },
  analytics: {
    eyebrow: "Analytics",
    title: "Understand your recruitment at a glance",
    subtitle:
      "The dashboard turns your own jobs, candidates, applications and interviews into a clear overview, so you can see where hiring is moving and where it is stuck.",
    points: [
      "Totals for jobs, candidates and applications",
      "Applications by status, hiring recommendation and interview outcome",
      "Application trends, score distribution and top jobs over time",
    ],
    card: {
      title: "Recruitment overview",
      period: "Last 30 days",
      kpis: ["Total jobs", "Candidates", "Applications", "Interviews"],
      pipelineTitle: "Hiring pipeline",
      stages: ["New", "Reviewing", "Shortlisted", "Interview"],
    },
  },
  trust: {
    eyebrow: "Why YolLab",
    title: "Not promises — capabilities that work today",
    subtitle: "YolLab is in early access. So instead of numbers and promises, here is what you can try for yourself today.",
    pillars: [
      {
        title: "AI-powered screening",
        text: "Every resume is compared with the job's requirements and turned into a structured summary.",
        points: [
          "Match score against the requirements",
          "Strengths, weaknesses and risks",
          "Missing requirements and skills",
          "The final decision always stays with HR",
        ],
      },
      {
        title: "The complete hiring workflow",
        text: "Every step from vacancy to decision in one workspace.",
        points: [
          "Vacancies and application forms",
          "Application tracking, stage by stage",
          "Candidate comparison and ranking",
          "Interview scheduling",
        ],
      },
      {
        title: "Security and data protection",
        text: "Protection is built into the system, not bolted on later.",
        points: [
          "Role-based access: separate HR and admin workspaces",
          "Each account sees only its own data",
          "Secure sign-in: hashed passwords, short-lived sessions",
          "AI provider keys stored encrypted",
        ],
      },
    ],
    earlyAccess: {
      badge: "MVP · Early access",
      title: "Be among the first to try YolLab",
      text: "The platform is getting ready for its first public launch. We invite HR professionals and companies to test it on real vacancies — your feedback shapes what we build next.",
      steps: [
        { title: "Try it", text: "Create an account and post your first vacancy." },
        { title: "Share feedback", text: "Tell us through the contact form what works and what is missing." },
        { title: "Improve it together", text: "Your suggestions help decide what comes next." },
      ],
      primary: "Join early access",
      secondary: "Share feedback",
    },
  },
  faq: {
    eyebrow: "FAQ",
    title: "Frequently asked questions",
    subtitle: "Can't find your answer? Get in touch through the contact section below.",
    items: [
      {
        q: "What is YolLab?",
        a: "YolLab is a hiring platform with two sides. Companies publish vacancies, collect applications, analyze resumes against job requirements and manage candidates and interviews. Candidates get a personal portal to follow their applications.",
      },
      {
        q: "Who is YolLab for?",
        a: "It is designed for recruiters, HR specialists and hiring teams — from companies that hire occasionally to teams managing several open positions at once.",
      },
      {
        q: "How does resume analysis work?",
        a: "The resume text is compared with the skills and experience the job requires. You get a match percentage, the lists of matched and missing skills, a short summary and a hiring recommendation. The result is a starting point for your review — the decision is always yours.",
      },
      {
        q: "Do I need technical knowledge?",
        a: "No. YolLab is built around everyday HR tasks: creating jobs, reviewing candidates and scheduling interviews. If you can use email and spreadsheets, you can use YolLab.",
      },
      {
        q: "Is my account protected?",
        a: "Yes. Passwords are never stored as plain text, sign-in sessions are short-lived and renewed securely, and only your account can see your vacancies and candidates. You can also sign in with Google and reset a forgotten password by email.",
      },
      {
        q: "Can I change the language?",
        a: "Yes. Use the language selector in the navigation bar to switch between Uzbek (Latin and Cyrillic), Russian and English.",
      },
      {
        q: "I'm a candidate. How do I track my application?",
        a: "Create a free candidate account (or sign in) and then submit the company's application form. Applications sent while signed in appear in your Candidate Portal with their status, timeline, interviews and resume fit. If you apply as a guest, important news (such as an interview) usually comes by email, and the link in that email lets you add the application to an account later.",
      },
      {
        q: "Does AI decide who gets hired?",
        a: "No. AI compares resumes with the job requirements to help the hiring team, and gives candidates a neutral view of their resume fit. Every hiring decision is made by people on the hiring team.",
      },
    ],
  },
  contact: {
    eyebrow: "Contact",
    title: "Have a question? We're here to help.",
    subtitle: "Questions about YolLab, your account or how it fits your hiring process — write to us.",
    emailLabel: "Email",
    firstName: "First name",
    lastName: "Last name",
    email: "Email",
    message: "Message",
    firstNamePlaceholder: "Jane",
    lastNamePlaceholder: "Doe",
    emailPlaceholder: "you@company.com",
    messagePlaceholder: "How can we help?",
    submit: "Send message",
    sending: "Sending…",
    submitHint: "We'll reply to the email address you enter. No account needed.",
    required: "This field is required.",
    invalidEmail: "Enter a valid email address.",
    tooLong: "Use at most {max} characters.",
    successTitle: "Message sent",
    success: "Thanks for reaching out! We'll get back to you soon.",
    sendAnother: "Send another message",
    errorNetwork: "We couldn't reach the server. Check your connection and try again.",
    errorValidation: "Some fields don't look right. Check them and try again.",
    errorRateLimited: "You've sent several messages in a short time. Please try again later.",
    errorServer: "Something went wrong on our side. Please try again in a moment.",
    alreadyUser: "Already have an account?",
    alreadyUserLink: "Log in to your workspace",
    signedInUser: "You're signed in.",
    signedInLink: "Open your workspace",
  },
  cta: {
    title: "One platform for both sides of hiring",
    subtitle: "Companies publish vacancies and decide. Candidates apply and always know where they stand.",
    primary: "Start hiring",
    secondary: "Log in",
    candidate: "Open candidate portal",
  },
  footer: {
    tagline: "Smarter hiring for companies, a clearer experience for candidates.",
    product: "Product",
    company: "Company",
    legal: "Legal",
    features: "Features",
    howItWorks: "How it works",
    analytics: "Analytics",
    contact: "Contact",
    faq: "FAQ",
    privacy: "Privacy Policy",
    terms: "Terms of Service",
    rights: "All rights reserved.",
  },
  legal: {
    demoBadge: "Demo version",
    updatedLabel: "Last updated",
    updatedDate: "8 December 2026",
    contactTitle: "Contact",
    contactText: "If you have a question, or want your data deleted, write to us through the contact form.",
    contactFormLink: "Open the contact form",
    seeAlso: "See also",
    back: "Back to home",
    privacy,
    terms,
  },
  notFound: {
    title: "Page not found",
    text: "The page you are looking for doesn't exist or has moved.",
    back: "Back to home",
  },
};

export type Dictionary = typeof en;
