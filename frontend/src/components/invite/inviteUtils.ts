export const USER_ID_PATTERN = /^[A-Za-z0-9._-]{3,32}$/;

const COMMON_PASSWORDS = new Set([
  "1234567890",
  "12345678901",
  "123456789012",
  "0123456789",
  "0987654321",
  "1111111111",
  "0000000000",
  "qwertyuiop",
  "qwerty1234",
  "qwerty12345",
  "qwertyuiop123",
  "abcdefghij",
  "abc1234567",
  "abc123456789",
  "password12",
  "password123",
  "password1234",
  "password12345",
  "password123456",
  "password123!",
  "password1!",
  "password!1",
  "p@ssw0rd123",
  "p@ssword123",
  "passw0rd123",
  "iloveyou123",
  "letmein123",
  "welcome123",
  "welcome1234",
  "administrator",
  "changeme123",
  "1q2w3e4r5t",
]);

export type PasswordStrength = {
  score: 0 | 1 | 2 | 3 | 4;
  tone: "idle" | "err" | "warn" | "ok";
  label: string;
  valid: boolean;
};

export function evaluatePasswordStrength(password: string): PasswordStrength {
  if (!password) {
    return { score: 0, tone: "idle", label: "At least 10 characters.", valid: false };
  }
  if (password.length < 10) {
    return { score: 1, tone: "err", label: "Too short. At least 10 characters.", valid: false };
  }
  if (password.length > 128) {
    return { score: 1, tone: "err", label: "Too long. At most 128 characters.", valid: false };
  }
  if (COMMON_PASSWORDS.has(password.toLowerCase())) {
    return { score: 1, tone: "err", label: "Too common. Choose a less common password.", valid: false };
  }

  let classes = 0;
  if (/[a-z]/.test(password)) classes += 1;
  if (/[A-Z]/.test(password)) classes += 1;
  if (/\d/.test(password)) classes += 1;
  if (/[^A-Za-z0-9]/.test(password)) classes += 1;

  let score: 2 | 3 | 4 = 2;
  if (password.length >= 14 || (password.length >= 10 && classes >= 3)) {
    score = 3;
  }
  if (password.length >= 18 || (password.length >= 12 && classes >= 3)) {
    score = 4;
  }

  if (score === 2) {
    return { score: 2, tone: "warn", label: "Okay. At least 10 characters.", valid: true };
  }
  if (score === 3) {
    return { score: 3, tone: "ok", label: "Strong. At least 10 characters.", valid: true };
  }
  return { score: 4, tone: "ok", label: "Very strong. At least 10 characters.", valid: true };
}

export function formatIstWeekdayDate(epochSeconds: number): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(new Date(epochSeconds * 1000));
}

export function formatIstShortDate(epochSeconds: number): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    month: "short",
    day: "numeric",
  }).format(new Date(epochSeconds * 1000));
}

export function formatIstCreatedDate(epochSeconds: number): string {
  const istKey = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });
  const nowKey = istKey.format(new Date());
  const date = new Date(epochSeconds * 1000);
  if (istKey.format(date) === nowKey) {
    return "Today";
  }
  return formatIstShortDate(epochSeconds);
}

export function formatLocalTimeFromEpoch(epochSeconds: number): string {
  return new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  })
    .format(new Date(epochSeconds * 1000))
    .toLowerCase();
}

export function maskEmailAddress(email: string | null | undefined): string {
  if (!email) {
    return "";
  }
  const atIndex = email.indexOf("@");
  if (atIndex <= 0) {
    return email;
  }
  return `${email.slice(0, 1)}•••@${email.slice(atIndex + 1)}`;
}

export function extractInviteToken(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  const pathMatch = trimmed.match(/\/invite\/([A-Za-z0-9_-]+)/);
  if (pathMatch?.[1]) {
    return pathMatch[1];
  }
  if (/^[A-Za-z0-9_-]{8,128}$/.test(trimmed)) {
    return trimmed;
  }
  return null;
}

const INVITER_KEY = "gwiz.invite_inviter";

export function rememberInviteInviter(inviter: string): void {
  try {
    sessionStorage.setItem(INVITER_KEY, inviter);
  } catch {
    // Storage may be unavailable.
  }
}

export function readRememberedInviter(): string | null {
  try {
    return sessionStorage.getItem(INVITER_KEY);
  } catch {
    return null;
  }
}
