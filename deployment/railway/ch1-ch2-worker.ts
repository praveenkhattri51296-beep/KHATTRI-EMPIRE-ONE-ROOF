// Unapplied Railway IaC partial for the air-gapped CH1 + CH2 readiness worker.
// No credentials, public domain, volumes, or YouTube publish authority declared.
// Operator review and scoped build context are required before any live apply.
import { defineRailway, project, service } from "railway/iac";

export const partial = "creator-ch1-ch2-readiness-worker";

export default defineRailway(() => {
  const worker = service("creator-ch1-ch2-readiness-worker", {
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "deployment/ch1_ch2_worker/Dockerfile",
    },
    deploy: {
      numReplicas: 1,
      healthcheckPath: "/one-roof",
      healthcheckTimeout: 30,
      restartPolicyType: "ON_FAILURE",
      restartPolicyMaxRetries: 3,
    },
  });
  return project("creator-ch1-ch2-monitor", { resources: [worker] });
});
