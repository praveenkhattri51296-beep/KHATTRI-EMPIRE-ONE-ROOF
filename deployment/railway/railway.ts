// Unapplied hosting-SMOKE draft only; this does not start the creator ecosystem.
// Do not apply to an existing project without an exact reviewed plan. A named
// partial limits declared ownership but does not itself prove an apply is safe.
// No GitHub source, public domain, volumes, secrets, workers or other services
// are declared. The separate shadow/ Dockerfile supplies the probe's runtime.
import { defineRailway, project, service } from "railway/iac";

export const partial = "creator-hosting-shadow";

export default defineRailway(() => {
  const shadow = service("creator-hosting-shadow", {
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "Dockerfile",
    },
    deploy: {
      numReplicas: 1,
      healthcheckPath: "/livez",
      healthcheckTimeout: 30,
      restartPolicyType: "ON_FAILURE",
      restartPolicyMaxRetries: 3,
    },
  });
  return project("creator-hosting-shadow", { resources: [shadow] });
});
