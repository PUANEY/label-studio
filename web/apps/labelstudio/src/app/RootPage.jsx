import { MzsShell } from "../mzs/shell/MzsShell";
import { ProjectRoutes } from "../routes/ProjectRoutes";
import { useOrgValidation } from "../hooks/useOrgValidation";

export const RootPage = ({ content }) => {
  useOrgValidation();

  return (
    <MzsShell>
      <ProjectRoutes content={content} />
    </MzsShell>
  );
};
