/**
 * English copy — the reference dictionary. Its shape is the `Dictionary` type
 * every other language must satisfy.
 *
 * Copy rule: describe only what the product actually does today. Numbers that
 * appear in illustrations are sample data and are labelled as such.
 */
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
    theme: "Theme",
    themeLight: "Light",
    themeDark: "Dark",
    themeSystem: "System",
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
    subtitle: "A short video for every menu: what HR can do there and which routine work YolLab takes off your hands. Recorded in the real product; captions in the videos are in Uzbek.",
    listLabel: "HR workspace menus",
    groups: ["Overview", "Hiring", "Insights", "System"],
    next: "Next video",
    note: "The company, candidates and numbers in the videos are made-up sample data.",
    videos: [
      { title: "Dashboard", short: "The whole pipeline on one page", text: "New applications, candidates and upcoming interviews, the stage funnel and recent activity: the page you start every day from." },
      { title: "Create a job (AI)", short: "A job and its form from a file", text: "Upload the requirements file and AI drafts the description, skills and the questions for candidates. Share the link; candidates can apply from their phone." },
      { title: "Jobs", short: "Every vacancy and its status", text: "All vacancies in one table: search, a candidate summary per job, an editable application form and the applications received." },
      { title: "Applications", short: "Resumes screened automatically", text: "New applications go through AI analysis in one click, each with a match score, so you know whom to review first." },
      { title: "AI resume analysis", short: "A clear verdict on every candidate", text: "Match score, matched and missing skills, strengths and risks, and the rank among other applicants. The final decision stays with HR." },
      { title: "Candidates", short: "Shortlisted people in one list", text: "Candidates grouped by hiring decision; the profile keeps interviews, form answers, resume and AI analysis together." },
      { title: "Interviews", short: "Scheduling and reminders", text: "Schedule an interview in one dialog: candidate, time, interviewer and a Meet or Zoom link. The candidate gets a Telegram message and a reminder." },
      { title: "Analytics", short: "Numbers for decisions", text: "Hiring funnel, AI score distribution and weekly trend: see at which stage candidates drop off." },
      { title: "Settings", short: "4 languages, theme, AI and Telegram", text: "Light or dark theme, Uzbek (Latin and Cyrillic), Russian and English, your own AI key and Telegram notifications." },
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
        a: "Create a free candidate account (or sign in) and then submit the company's application form. Applications sent while signed in appear in your Candidate Portal with their status, timeline, interviews and resume fit. Applications sent as a guest can't be added to an account later.",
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
    privacyTitle: "Privacy Policy",
    termsTitle: "Terms of Service",
    placeholder:
      "This document is being prepared and will be published here. If you have a question about how your data is handled in the meantime, please use the contact section.",
    back: "Back to home",
  },
  notFound: {
    title: "Page not found",
    text: "The page you are looking for doesn't exist or has moved.",
    back: "Back to home",
  },
};

export type Dictionary = typeof en;
