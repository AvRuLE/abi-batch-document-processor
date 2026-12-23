import type { ReactNode } from "react";
import { describeReadError } from "./read";

const dateTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

export function LocalTime({ timestamp }: { timestamp: string }) {
  return <time dateTime={timestamp} title={timestamp}>{dateTime.format(new Date(timestamp))}</time>;
}

export function ClaimsNotice({ title, children, alert = false }: {
  title: string;
  children?: ReactNode;
  alert?: boolean;
}) {
  return (
    <div className="claims-notice" role={alert ? "alert" : "status"}>
      <strong>{title}</strong>
      {children}
    </div>
  );
}

export function ReadError({ title, error, retry }: {
  title: string;
  error: unknown;
  retry: () => void;
}) {
  return (
    <ClaimsNotice title={title} alert>
      <p>{describeReadError(error)}</p>
      <button className="claims-secondary" type="button" onClick={retry}>Try again</button>
    </ClaimsNotice>
  );
}
