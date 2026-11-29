import { CANDIDATE_HOME } from "../context/CandidateAuthContext";
import type { TelegramKind } from "../services/telegramService";

/**
 * Where to go once signed in: the bot's `next` page when it is a same-site
 * page of that side (an HR session cannot open Candidate Portal pages and
 * vice versa), otherwise that side's home. Never an absolute URL.
 */
export function launchDestination(kind: TelegramKind, next: string | null): string {
  const home = kind === "hr" ? "/dashboard" : CANDIDATE_HOME;
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return home;
  const portalPage = next === CANDIDATE_HOME || next.startsWith(`${CANDIDATE_HOME}/`);
  return portalPage === (kind === "candidate") ? next : home;
}
