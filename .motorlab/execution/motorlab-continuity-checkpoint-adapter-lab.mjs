import {evaluateContinuityStopLab} from "./motorlab-continuity-pillar-lab.mjs";
/**
 * LAB policy transition adapter. This function never launches jobs, approves writes,
 * bypasses protected boundaries or pretends to be a persistent executor.
 * The existing Execution Continuity coordinator must invoke it at real control points.
 */
export function reconcileContinuityCheckpointLab({approved=false,scopeChange=false,protectedBoundary=false,manualActionRequired=false,decisionRequired=false,externalBlocked=false,hostUnavailable=false,projectComplete=false,reason=null,operationId,checkpointId,nextTaskId=null}={}){
 if(typeof operationId!=="string"||!operationId.trim())throw Error("MISSING_OPERATION_ID");
 if(typeof checkpointId!=="string"||!checkpointId.trim())throw Error("MISSING_CHECKPOINT_ID");
 const verdict=evaluateContinuityStopLab({approved,scopeChange,protectedBoundary,manualActionRequired,decisionRequired,externalBlocked,hostUnavailable,projectComplete,reason});
 const next=verdict.decision==="CONTINUE"&&typeof nextTaskId==="string"&&nextTaskId.trim()?nextTaskId:null;
 return Object.freeze({operationId,checkpointId,decision:verdict.decision,reason:verdict.reason,requiresUser:verdict.requiresUser,nextTaskId:next,dispatchAllowed:verdict.decision==="CONTINUE"&&next!==null,needsScheduler:verdict.decision==="CONTINUE"&&next===null});
}

// A cached Pollicino packet is a hint, never a source of write authority.
// The existing Project Continuity registry supplies the canonical ledger;
// the caller reads the exact GitHub ref and compares its two exact SHAs.
const isOid = (s) => typeof s === "string" && /^[a-f0-9]{40}$/.test(s);
const nonempty = (s) => typeof s === "string" && s.trim() === s && s.length > 0;
const repoKey = (s) => nonempty(s) && /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(s) ? s.toLowerCase() : null;

export function verifyCurrentResumeLab({operationId,checkpointId,repository,evidence}={}) {
 const wait = (reason) => ({decision:"WAIT",reason});
 const {ledger,live,verifiedWork} = evidence ?? {};
 if(!ledger || live?.verified!==true) return wait("RESUME_EVIDENCE_REQUIRED");
 const key = repoKey(repository);
 if(!key || repoKey(ledger.repository)!==key || repoKey(live.repository)!==key) return wait("RESUME_PROJECT_MISMATCH");
 if(ledger.operationId!==operationId || ledger.checkpointId!==checkpointId) return wait("RESUME_CHECKPOINT_CHANGED");
 if(!nonempty(ledger.ref) || live.ref!==ledger.ref ||
    /^(?:refs\/heads\/)?(?:main|master|production|madre|mother|candidate|candidata|archive)(?:$|\/)/i.test(live.ref)) return wait("RESUME_REF_MISMATCH");
 if(live.conflictingWrite===true) return wait("RESUME_WRITE_LOCKED");
 if(!isOid(ledger.lastVerifiedHead) || !isOid(live.head)) return wait("RESUME_ANCESTRY_UNVERIFIED");
 // Evidence independent of the cached resume record, from the existing
 // approved work/decision provenance for this operation. An old registry
 // record and its equally old Git branch agreeing cannot authorize a write.
 if(verifiedWork?.verified!==true || repoKey(verifiedWork.repository)!==key ||
    verifiedWork.operationId!==operationId || !isOid(verifiedWork.head) ||
    !nonempty(verifiedWork.decisionId)) return wait("RESUME_CURRENT_WORK_UNVERIFIED");
 if(ledger.lastVerifiedHead!==verifiedWork.head || ledger.decisionId!==verifiedWork.decisionId)
    return wait("RESUME_LEDGER_BEHIND_VERIFIED_WORK");
 if(live.head!==ledger.lastVerifiedHead && !(live.relation==="descendant" &&
    live.comparedBase===ledger.lastVerifiedHead && live.comparedHead===live.head)) return wait("RESUME_ANCESTRY_UNVERIFIED");
 if(!nonempty(ledger.decisionId) || !nonempty(ledger.nextTaskId) ||
    !Array.isArray(ledger.completedTaskIds) || !ledger.completedTaskIds.every(nonempty) ||
    ledger.completedTaskIds.includes(ledger.nextTaskId)) return wait("RESUME_LEDGER_INCOMPLETE");
 return {decision:"CONTINUE",reason:"RESUME_VERIFIED",nextTaskId:ledger.nextTaskId,
    completedTaskIds:[...ledger.completedTaskIds],
    target:Object.freeze({repository:ledger.repository,ref:ledger.ref,expectedHead:live.head,decisionId:ledger.decisionId})};
}
