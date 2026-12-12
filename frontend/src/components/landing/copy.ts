import actionsDarkImg from "./assets/actions-dark.webp";
import approveKeyImg from "./assets/approve-key.webp";
import calendarMonthDarkImg from "./assets/calendar-month-dark.webp";
import driveGridDarkImg from "./assets/drive-grid-dark.webp";
import gmailReaderDarkImg from "./assets/gmail-reader-dark.webp";
import heroChatDarkImg from "./assets/hero-chat-dark.webp";
import phoneActionsDarkImg from "./assets/phone-actions-dark.webp";
import phoneChatDarkImg from "./assets/phone-chat-dark.webp";
import phoneGmailDarkImg from "./assets/phone-gmail-dark.webp";
import sparkCtaImg from "./assets/spark-cta.webp";
import sparkHeroImg from "./assets/spark-hero.webp";

export type AssetSpec = {
  src: string;
  width: number;
  height: number;
  alt: string;
};

export const navLinks = [
  { href: "#how", label: "How it works" },
  { href: "#apps", label: "Apps" },
  { href: "#privacy", label: "Privacy" },
  { href: "#faq", label: "FAQ" },
] as const;

export const heroContent = {
  titleStart: "Your Workspace, handled.",
  titleAccent: "You approve every send.",
  desktopBody:
    "Ask GWiz to reply, schedule or find a file. It drafts the work beside your live Gmail, Calendar and Drive, and nothing goes out until you click.",
  phoneBody: "Ask GWiz to reply, schedule or find a file. Nothing goes out until you click.",
  secondaryCta: "See how it works",
  spark: {
    src: sparkHeroImg,
    width: 920,
    height: 720,
    alt: "",
  } satisfies AssetSpec,
  desktopShot: {
    src: heroChatDarkImg,
    width: 1440,
    height: 900,
    alt: "GWiz showing a reply draft waiting for approval next to the Gmail thread",
  } satisfies AssetSpec,
  phoneShot: {
    src: phoneChatDarkImg,
    width: 390,
    height: 844,
    alt: "A reply waiting for approval in GWiz on a phone",
  } satisfies AssetSpec,
  draftChip: {
    title: "Send this reply?",
    badge: "Needs your OK",
    quote: "“3 pm on Thursday works for me.”",
    primary: "Send reply",
    secondary: "Edit",
  },
  sentChip: "Sent to Priya",
  checkedChip: "Checked Thursday: free 2–5 pm",
};

export type StepItem = {
  number: string;
  title: string;
  body: string;
  accent?: boolean;
};

export const stepsHeading = "Ask. Check. Approve.";

export const desktopSteps: StepItem[] = [
  {
    number: "1",
    title: "Ask in plain words",
    body: "“Tell Priya 3 pm Thursday works.” GWiz reads the thread and checks your calendar.",
  },
  {
    number: "2",
    title: "Check the draft",
    body: "The reply, invite or file change appears as a card. Edit any word, or cancel it.",
  },
  {
    number: "3",
    title: "You press Send",
    body: "Only your click sends it. GWiz shows what went out and where to find it.",
    accent: true,
  },
];

export const phoneSteps: StepItem[] = [
  {
    number: "1",
    title: "Ask in plain words",
    body: "GWiz reads the thread and checks your calendar.",
  },
  {
    number: "2",
    title: "Check the draft",
    body: "Edit any word, or cancel it.",
  },
  {
    number: "3",
    title: "You press Send",
    body: "Only your click sends it.",
    accent: true,
  },
];

export const featureRowsContent = {
  actions: {
    title: "Your mail, turned into a to-do list",
    desktopBody:
      "Actions finds the emails that need you, ranks them by urgency and drafts each reply. Review it, ask for a rewrite, then send or mark it done.",
    phoneBody: "Actions finds what needs you and drafts each reply.",
    desktopShot: {
      src: actionsDarkImg,
      width: 1440,
      height: 900,
      alt: "The Actions inbox with a suggested reply",
    } satisfies AssetSpec,
    phoneShot: {
      src: phoneActionsDarkImg,
      width: 390,
      height: 844,
      alt: "An action's suggested reply on a phone",
    } satisfies AssetSpec,
  },
  context: {
    title: "It sees what you’re looking at",
    body: "Open a thread, an event or a file and GWiz uses it as context. No copying, no pasting, and a chip shows exactly what it can see.",
    shot: {
      src: gmailReaderDarkImg,
      width: 1440,
      height: 900,
      alt: "GWiz looking at an open Gmail thread with a summary",
    } satisfies AssetSpec,
  },
};

export type DesktopAppCard =
  | {
      kind: "screenshot";
      id: string;
      title: string;
      body: string;
      image: AssetSpec;
    }
  | {
      kind: "docs" | "classroom" | "tasks";
      id: string;
      title: string;
      body: string;
    };

export type PhoneAppCard =
  | {
      kind: "screenshot";
      id: string;
      title: string;
      body: string;
      image: AssetSpec;
      crop: "phone" | "panel";
    }
  | {
      kind: "more";
      id: string;
      title: string;
      body: string;
    };

export const appsSectionContent = {
  title: "Ten apps, one panel",
  subtitle: "Gmail, Calendar, Drive and seven more, live beside the chat.",
  desktopCards: [
    {
      kind: "screenshot",
      id: "gmail",
      title: "Gmail",
      body: "Summaries, replies and clean-up, with your OK.",
      image: {
        src: gmailReaderDarkImg,
        width: 1440,
        height: 900,
        alt: "Gmail panel",
      },
    },
    {
      kind: "screenshot",
      id: "calendar",
      title: "Calendar",
      body: "Free slots found, invites drafted, nothing booked alone.",
      image: {
        src: calendarMonthDarkImg,
        width: 1440,
        height: 900,
        alt: "Calendar panel",
      },
    },
    {
      kind: "screenshot",
      id: "drive",
      title: "Drive",
      body: "Find a file, preview it, ask about it.",
      image: {
        src: driveGridDarkImg,
        width: 1440,
        height: 900,
        alt: "Drive panel",
      },
    },
    {
      kind: "docs",
      id: "docs-sheets-slides",
      title: "Docs, Sheets, Slides",
      body: "Summarise any file you open.",
    },
    {
      kind: "classroom",
      id: "classroom",
      title: "Classroom",
      body: "Coursework, due dates and grades.",
    },
    {
      kind: "tasks",
      id: "tasks-contacts-chat",
      title: "Tasks, Contacts, Chat",
      body: "Lists, people and spaces, in reach.",
    },
  ] satisfies DesktopAppCard[],
  phoneCards: [
    {
      kind: "screenshot",
      id: "gmail",
      title: "Gmail",
      body: "Replies with your OK.",
      crop: "phone",
      image: {
        src: phoneGmailDarkImg,
        width: 390,
        height: 844,
        alt: "Gmail panel",
      },
    },
    {
      kind: "screenshot",
      id: "calendar",
      title: "Calendar",
      body: "Free slots, drafted invites.",
      crop: "panel",
      image: {
        src: calendarMonthDarkImg,
        width: 1440,
        height: 900,
        alt: "Calendar panel",
      },
    },
    {
      kind: "screenshot",
      id: "drive",
      title: "Drive",
      body: "Find, preview, ask.",
      crop: "panel",
      image: {
        src: driveGridDarkImg,
        width: 1440,
        height: 900,
        alt: "Drive panel",
      },
    },
    {
      kind: "more",
      id: "more",
      title: "+ 7 more",
      body: "Docs, Sheets, Slides, Contacts, Classroom, Chat, Tasks.",
    },
  ] satisfies PhoneAppCard[],
};

export const pocketContent = {
  title: "In your pocket, too",
  body: "Approve a reply on the bus. The phone layout keeps chat, Actions and your apps one tap apart.",
  phones: [
    {
      src: phoneGmailDarkImg,
      width: 390,
      height: 844,
      alt: "Gmail on a phone",
      slot: "left" as const,
    },
    {
      src: phoneChatDarkImg,
      width: 390,
      height: 844,
      alt: "A reply waiting for approval on a phone",
      slot: "center" as const,
    },
    {
      src: phoneActionsDarkImg,
      width: 390,
      height: 844,
      alt: "An action's suggested reply on a phone",
      slot: "right" as const,
    },
  ],
};

export const privacyContent = {
  title: "Nothing leaves without your click.",
  cta: "Read the privacy policy",
  keyImage: {
    src: approveKeyImg,
    width: 720,
    height: 720,
    alt: "",
  } satisfies AssetSpec,
  desktopCards: [
    {
      title: "Approval on every send",
      body: "Emails, invites and file changes wait as drafts until you approve them.",
    },
    {
      title: "Your data stays yours",
      body: "We don’t sell your data, serve ads, or use Google user data to train generalized AI models.",
    },
    {
      title: "Delete it any time",
      body: "Remove your chats, memory and Google access from Settings in one step.",
    },
  ],
  phoneCards: [
    {
      title: "Approval on every send",
      body: "Drafts wait until you approve them.",
    },
    {
      title: "Your data stays yours",
      body: "No selling, no ads, no training general AI models on Google user data.",
    },
    {
      title: "Delete it any time",
      body: "From Settings, in one step.",
    },
  ],
};

export const faqContent = {
  title: "Questions",
  desktopItems: [
    {
      question: "Does GWiz send anything on its own?",
      answer: "No. Every email, invite and file change shows up as a draft you approve, edit or cancel.",
    },
    {
      question: "Which Google apps does it work with?",
      answer: "Gmail, Calendar, Drive, Docs, Sheets, Slides, Contacts, Classroom, Google Chat and Tasks.",
    },
    {
      question: "Who can use it right now?",
      answer: "GWiz is in a private preview. Sign-in is open to invited testers.",
    },
    {
      question: "Which AI does it use?",
      answer:
        "Free tiers of Google Gemini, with OpenRouter and Groq as backups. On free tiers, provider terms may allow them to use submitted content to improve their services. Details are in the privacy policy.",
    },
  ],
  phoneItems: [
    {
      question: "Does GWiz send anything on its own?",
      answer: "No. Every email, invite and file change is a draft you approve, edit or cancel.",
    },
    {
      question: "Who can use it right now?",
      answer: "A private preview, open to invited testers.",
    },
    {
      question: "Which AI does it use?",
      answer: "Free tiers of Gemini, with OpenRouter and Groq as backups; see the privacy policy.",
    },
  ],
};

export const closingContent = {
  title: "Get through your Workspace faster.",
  spark: {
    src: sparkCtaImg,
    width: 880,
    height: 720,
    alt: "",
  } satisfies AssetSpec,
};

export const footerLinks = [
  { href: "/privacy", label: "Privacy" },
  { href: "/terms", label: "Terms" },
  { href: "mailto:support@trygwiz.live", label: "support@trygwiz.live" },
] as const;
