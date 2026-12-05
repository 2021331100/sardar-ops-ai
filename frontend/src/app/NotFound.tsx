// Shown for an unknown address (inside the shell) and for a page that failed to render (outside it),
// in place of the router's built-in developer error screen.
import { Link, isRouteErrorResponse, useRouteError } from "react-router-dom";
import { CircleAlert, MapPinOff } from "lucide-react";
import { Empty, Panel } from "../ui";

const home = (
  <Link className="font-semibold text-accent underline" to="/">
    Go to the overview
  </Link>
);

export function NotFound() {
  return (
    <Panel>
      <Empty
        icon={MapPinOff}
        title="Page not found"
        hint="This address is not a page of SARDAR OPS AI. Use the menu on the left, or start from the overview."
        action={home}
      />
    </Panel>
  );
}

export function RouteError() {
  const error = useRouteError();
  const detail = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : "unknown error";
  return (
    <div className="mx-auto max-w-2xl p-8">
      <Panel>
        <Empty
          icon={CircleAlert}
          title="This page could not be shown"
          hint={`Reload the page; if it happens again, the details below help us find it. (${detail})`}
          action={home}
        />
      </Panel>
    </div>
  );
}
