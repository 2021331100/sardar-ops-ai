// Owner: Sagor. Used only by H0 placeholders until each owner replaces their file
// (src/ui is Ebratul's, so placeholders do not depend on it).
export function Placeholder({ title, owner }: { title: string; owner: string }) {
  return (
    <div className="rounded-md border border-border bg-surface px-4 py-6 text-text-3">
      <div className="text-text-2">{title}</div>
      <div className="text-xs">Not built yet. Owner: {owner}.</div>
    </div>
  );
}
