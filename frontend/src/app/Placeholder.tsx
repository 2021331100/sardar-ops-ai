// Owner: Sagor. Used only by placeholders until each owner replaces their file.
import { Empty } from "../ui";

export function Placeholder({ title, owner }: { title: string; owner: string }) {
  return <Empty title={`${title}: not built yet`} hint={`Owner: ${owner}.`} />;
}
