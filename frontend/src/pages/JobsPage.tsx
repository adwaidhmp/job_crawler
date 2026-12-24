import { JobResults } from "../components/JobResults";
import { PageHeader } from "../components/ui";

export const JobsPage = () => (
  <><PageHeader title="All matches" description="Every open job your searches have found. When several searches match a job, you see its best score." /><JobResults /></>
);
