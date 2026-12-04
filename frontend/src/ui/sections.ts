/**
 * Section colours: every page, and every panel inside it, can carry its own colour family so a reader
 * knows where they are and which block is which. A section colour names a place, never a state:
 * severity, refusal and recovery keep the meaning tones (sev1, sev2, ok, info) on Badge, Banner and Panel.
 *
 * Class strings are written out in full so Tailwind finds them; never build them from the family name.
 */
/** Same list as tailwind-preset.ts `sectionFamilies` and tokens.css --sec-*. */
export type SectionFamily = "leaf" | "sky" | "teal" | "ochre" | "plum" | "indigo" | "moss" | "slate";

export interface SectionClasses {
  /** Text and icon in the family colour. */
  text: string;
  /** Tinted background. */
  soft: string;
  /** Tinted edge around a soft fill. */
  border: string;
  /** Top strip of a panel or card. */
  strip: string;
  /** Left edge of a page header or a list item. */
  edge: string;
  /** Solid fill (icon tile on a white header). */
  solid: string;
  /** Hover: border and tint for a clickable card in this family. */
  hover: string;
  /** Solid fill for a small marker (a badge dot). */
  dotBg: string;
  /** Bottom edge: the underline of a selected tab. */
  underline: string;
}

export const SECTION: Record<SectionFamily, SectionClasses> = {
  leaf: {
    text: "text-sec-leaf", soft: "bg-sec-leaf-soft", border: "border-sec-leaf-border", strip: "border-t-sec-leaf", edge: "border-l-sec-leaf",
    solid: "bg-sec-leaf text-on-accent", hover: "hover:border-sec-leaf-border hover:bg-sec-leaf-soft", dotBg: "bg-sec-leaf", underline: "border-b-sec-leaf",
  },
  sky: {
    text: "text-sec-sky", soft: "bg-sec-sky-soft", border: "border-sec-sky-border", strip: "border-t-sec-sky", edge: "border-l-sec-sky",
    solid: "bg-sec-sky text-on-accent", hover: "hover:border-sec-sky-border hover:bg-sec-sky-soft", dotBg: "bg-sec-sky", underline: "border-b-sec-sky",
  },
  teal: {
    text: "text-sec-teal", soft: "bg-sec-teal-soft", border: "border-sec-teal-border", strip: "border-t-sec-teal", edge: "border-l-sec-teal",
    solid: "bg-sec-teal text-on-accent", hover: "hover:border-sec-teal-border hover:bg-sec-teal-soft", dotBg: "bg-sec-teal", underline: "border-b-sec-teal",
  },
  ochre: {
    text: "text-sec-ochre", soft: "bg-sec-ochre-soft", border: "border-sec-ochre-border", strip: "border-t-sec-ochre", edge: "border-l-sec-ochre",
    solid: "bg-sec-ochre text-on-accent", hover: "hover:border-sec-ochre-border hover:bg-sec-ochre-soft", dotBg: "bg-sec-ochre", underline: "border-b-sec-ochre",
  },
  plum: {
    text: "text-sec-plum", soft: "bg-sec-plum-soft", border: "border-sec-plum-border", strip: "border-t-sec-plum", edge: "border-l-sec-plum",
    solid: "bg-sec-plum text-on-accent", hover: "hover:border-sec-plum-border hover:bg-sec-plum-soft", dotBg: "bg-sec-plum", underline: "border-b-sec-plum",
  },
  indigo: {
    text: "text-sec-indigo", soft: "bg-sec-indigo-soft", border: "border-sec-indigo-border", strip: "border-t-sec-indigo", edge: "border-l-sec-indigo",
    solid: "bg-sec-indigo text-on-accent", hover: "hover:border-sec-indigo-border hover:bg-sec-indigo-soft", dotBg: "bg-sec-indigo", underline: "border-b-sec-indigo",
  },
  moss: {
    text: "text-sec-moss", soft: "bg-sec-moss-soft", border: "border-sec-moss-border", strip: "border-t-sec-moss", edge: "border-l-sec-moss",
    solid: "bg-sec-moss text-on-accent", hover: "hover:border-sec-moss-border hover:bg-sec-moss-soft", dotBg: "bg-sec-moss", underline: "border-b-sec-moss",
  },
  slate: {
    text: "text-sec-slate", soft: "bg-sec-slate-soft", border: "border-sec-slate-border", strip: "border-t-sec-slate", edge: "border-l-sec-slate",
    solid: "bg-sec-slate text-on-accent", hover: "hover:border-sec-slate-border hover:bg-sec-slate-soft", dotBg: "bg-sec-slate", underline: "border-b-sec-slate",
  },
};

export interface PageSection {
  path: string;
  title: string;
  color: SectionFamily;
  /** One sentence: what this page is for, from the on-call engineer's side. */
  purpose: string;
}

/**
 * One colour and one purpose line per page. The nav (Shell) and each page's PageHeader read the same
 * entry, so the colour a reader clicks in the nav is the colour they land on.
 */
export const PAGES: readonly PageSection[] = [
  { path: "/", title: "Overview", color: "leaf",
    purpose: "What needs you now: open incidents, steps waiting for approval, budget burn and platform health." },
  { path: "/incidents", title: "Incidents", color: "sky",
    purpose: "Every incident from detection to closure. Open one to see its cause, impact, plan and history." },
  { path: "/slo", title: "SLO & budget", color: "teal",
    purpose: "How each service is doing against its objective, and how fast it is spending its error budget." },
  { path: "/scenarios", title: "Scenarios", color: "ochre",
    purpose: "Load a fixture scenario and replay it through the pipeline. Every replay is kept as its own run." },
  { path: "/approvals", title: "Approvals", color: "plum",
    purpose: "Steps the safety chain held for a person. Approve, reject or escalate each one, with your reason." },
  { path: "/controls", title: "Controls", color: "indigo",
    purpose: "How much the agent may do on its own: the kill switch, autonomy levels, budgets and allowed tools." },
  { path: "/learn", title: "Learn", color: "moss",
    purpose: "How well attribution did on closed incidents, and the corrections people made along the way." },
  { path: "/platform", title: "Platform", color: "slate",
    purpose: "The platform's own health: both API instances, the worker queue, the store and their traces." },
];

/** The page entry for a route path (longest matching prefix), e.g. "/incidents/INC-0003" -> Incidents. */
export function sectionFor(pathname: string): PageSection | undefined {
  return [...PAGES]
    .filter((p) => (p.path === "/" ? pathname === "/" : pathname === p.path || pathname.startsWith(`${p.path}/`)))
    .sort((a, b) => b.path.length - a.path.length)[0];
}
