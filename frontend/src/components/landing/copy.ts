export type FeatureId = "gmail" | "calendar" | "drive" | "contacts";

export type UseCaseIcon =
  | "mail"
  | "calendar"
  | "folder"
  | "threads"
  | "meeting"
  | "classroom";

export type UseCase = {
  icon: UseCaseIcon;
  title: string;
  description: string;
};

export const featureTabs: Array<{
  id: FeatureId;
  label: string;
  eyebrow: string;
  title: string;
  description: string;
  bullets: string[];
  previewTitle: string;
  previewMeta: string;
}> = [
  {
    id: "gmail",
    label: "Gmail",
    eyebrow: "Inbox",
    title: "Draft, reply, summarize, and clean up threads.",
    description:
      "Use the open thread or selected messages as context, then review every draft before anything is sent.",
    bullets: ["Summarize long conversations", "Prepare replies with the right recipient", "Review bulk cleanup before execution"],
    previewTitle: "Internship thread summary",
    previewMeta: "3 messages selected -> reply draft waiting for approval",
  },
  {
    id: "calendar",
    label: "Calendar",
    eyebrow: "Schedule",
    title: "Find times, schedule, and prep for what is next.",
    description:
      "Browse upcoming events, ask for meeting context, and let GWiz prepare invites without skipping review.",
    bullets: ["Check weekly agenda", "Draft meeting invites", "Surface attendee context"],
    previewTitle: "Tomorrow's planning block",
    previewMeta: "Availability checked -> calendar invite staged",
  },
  {
    id: "drive",
    label: "Drive",
    eyebrow: "Files",
    title: "Find, organize, and summarize your files.",
    description:
      "Select one file or a group of Drive items, then ask GWiz to summarize, move, or organize them.",
    bullets: ["Search folders", "Preview Drive details", "Prepare file actions for approval"],
    previewTitle: "Research notes folder",
    previewMeta: "5 files selected -> organization plan ready",
  },
  {
    id: "contacts",
    label: "Contacts",
    eyebrow: "People",
    title: "Look up the right people before you act.",
    description:
      "Resolve people, courses, and spaces from Workspace context so actions stay grounded in visible selections.",
    bullets: ["Confirm recipients", "Use selected people as context", "Avoid ungrounded Workspace actions"],
    previewTitle: "Recipient match",
    previewMeta: "Directory result verified -> email draft gated",
  },
];

export const servicePills = ["Gmail", "Calendar", "Drive", "Docs", "Sheets", "Slides", "People", "Classroom", "Chat", "Tasks"];

export const useCases: UseCase[] = [
  {
    icon: "mail",
    title: "Draft from Gmail context",
    description: "GWiz reads the selected thread, drafts the reply, and keeps send behind your approval.",
  },
  {
    icon: "calendar",
    title: "Prepare from your calendar",
    description: "Scan the week, find conflicts, pull meeting context, and stage invites you can inspect.",
  },
  {
    icon: "folder",
    title: "Organize Drive files",
    description: "Sort files into a cleaner structure, flag duplicates, and review moves before they run.",
  },
  {
    icon: "threads",
    title: "Summarize long conversations",
    description: "Turn crowded threads into decisions and next steps while the source stays close.",
  },
  {
    icon: "meeting",
    title: "Schedule follow-up work",
    description: "Use attendee and availability context to prepare holds, rooms, and reminders.",
  },
  {
    icon: "mail",
    title: "Clean up inbox noise",
    description: "Collect promotional or low-priority emails into a review list before anything is archived.",
  },
];

export const howSteps = [
  {
    title: "Connect",
    description: "Sign in with Google and grant only the Workspace access you choose.",
  },
  {
    title: "Review",
    description: "GWiz prepares actions with visible context and holds every change for approval.",
  },
  {
    title: "Act",
    description: "Approve, edit, or cancel with one click while the assistant keeps the workspace in view.",
  },
];

export const trustPoints = [
  "Confirmation-gated actions for email, calendar, and file changes.",
  "Scoped Google permissions remain visible before you expand access.",
  "Nothing is sent, edited, moved, or deleted without your explicit approval.",
  "Session state stays tied to your signed-in Workspace identity.",
];

export const faqs = [
  {
    question: "What is GWiz?",
    answer:
      "GWiz is a Google Workspace assistant for browsing Gmail, Calendar, Drive, and related services from one reviewable chat surface.",
  },
  {
    question: "Which Google services does it work with?",
    answer:
      "The current app includes Gmail, Calendar, Drive, Docs, Sheets, Slides, People, Classroom, Chat, and Tasks panels.",
  },
  {
    question: "Will it send or change anything without asking?",
    answer:
      "No. State-changing Workspace actions are prepared for review first, so you can approve, edit, or cancel before execution.",
  },
  {
    question: "What permissions does it need?",
    answer:
      "GWiz starts with Google sign-in and asks for Workspace scopes as features need them. The app keeps permission upgrades visible in the UI.",
  },
  {
    question: "Is my data stored?",
    answer:
      "Chat sessions and review state are persisted for continuity. Workspace content is shown through the connected account and used to ground the current task.",
  },
  {
    question: "Which browsers are supported?",
    answer:
      "The web app runs in modern desktop browsers. Voice dictation depends on browser speech-recognition support.",
  },
];
