// Unapplied CH1-only local-file observer draft: NOT the whole ecosystem.
// No source, domain, volume, provider credential or auto-restart is declared.
// Without separately scoped inputs this worker will report attention and exit.
// A named partial does not guarantee that applying a plan is non-destructive.
import { defineRailway, project, service } from "railway/iac";

export const partial = "creator-ch1-local-observer";

export default defineRailway(() => {
  const observer = service("creator-ch1-local-observer", {
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "Dockerfile",
    },
    deploy: {
      numReplicas: 1,
      restartPolicyType: "NEVER",
    },
  });
  return project("creator-observer-staging", { resources: [observer] });
});
