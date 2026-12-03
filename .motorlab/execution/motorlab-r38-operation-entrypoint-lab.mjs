import {executeApprovedContinuityGraphLab} from "./motorlab-r38-execution-bridge-lab.mjs";
import {reconcileContinuityCheckpointLab,verifyCurrentResumeLab} from "./motorlab-continuity-checkpoint-adapter-lab.mjs";
/** LAB operational entrypoint for an approved, finite set of execution phases.
 * Uses the existing Execution Fabric; R38 is the only continuation policy.
 * No background claims and no duplicate scheduler. */

class ResumeWait extends Error {}

export async function runMotorLabOperationR38({operationId,checkpointId,approved=false,scopeChange=false,protectedBoundary=false,phases=[],worker,onCheckpoint,executionOptions={},verifyProjectComplete,resume=false,repository,readResumeEvidence}={}){
 if(!Array.isArray(phases))throw Error("INVALID_PHASES");
 const completed=[];let checkpoint=checkpointId;
 const initial=reconcileContinuityCheckpointLab({operationId,checkpointId:checkpoint,approved,scopeChange,protectedBoundary,nextTaskId:phases[0]?.tasks?.[0]?.id||null});
 if(initial.decision!=="CONTINUE")return {decision:initial.decision,reason:initial.reason,completed,checkpointId:checkpoint};
 let verifiedResume;
 const readCurrentResume=async(taskId)=>{
  let evidence;
  try {
   if(typeof readResumeEvidence==="function") evidence=await readResumeEvidence({repository,operationId,checkpointId:checkpoint,taskId});
  } catch { return {decision:"WAIT",reason:"RESUME_EVIDENCE_UNAVAILABLE"}; }
  return verifyCurrentResumeLab({operationId,checkpointId:checkpoint,repository,evidence});
 };
 if(resume){
  verifiedResume=await readCurrentResume();
  if(verifiedResume.decision!=="CONTINUE")return {...verifiedResume,completed,checkpointId:checkpoint};
  const done=new Set(verifiedResume.completedTaskIds);
  phases=phases.map(phase=>{
   if(!Array.isArray(phase.tasks))throw Error("INVALID_PHASE_GRAPH");
   return {...phase,tasks:phase.tasks.filter(t=>!done.has(t.id))
      .map(t=>({...t,...(Array.isArray(t.deps)?{deps:t.deps.filter(id=>!done.has(id))}:{})}))};
  }).filter(phase=>phase.tasks.length);
  if(phases[0]?.tasks[0]?.id!==verifiedResume.nextTaskId)
   return {decision:"WAIT",reason:"RESUME_REPLAN_FROM_LEDGER",completed,checkpointId:checkpoint};
 }
 if(!phases.length)throw Error("NO_VERIFIED_PHASES");
 for(let i=0;i<phases.length;i++){
  const phase=phases[i];
  if(!Array.isArray(phase.tasks)||!phase.tasks.length)throw Error("INVALID_PHASE_GRAPH");
  const nextTaskId=phases[i+1]?.tasks?.[0]?.id||null;
  const guardedWorker=resume?async(task,context)=>{
   if(task.kind!=="write" && task.kind!=="integration")return worker(task,context);
   const current=await readCurrentResume(task.id);
   if(current.decision!=="CONTINUE")throw new ResumeWait(current.reason);
   if(current.target.ref!==verifiedResume.target.ref ||
      current.target.decisionId!==verifiedResume.target.decisionId ||
      current.completedTaskIds.includes(task.id))throw new ResumeWait("RESUME_REPLAN_FROM_LEDGER");
   // The existing writer must use this exact ref and an expected-HEAD check
   // at mutation time. This read-only guard cannot lock an external provider.
   return worker(task,{...context,resume:current.target});
  }:worker;
  let outcome;
  try{
   outcome=await executeApprovedContinuityGraphLab({operationId,checkpointId:checkpoint,approved,scopeChange,protectedBoundary,tasks:phase.tasks,worker:guardedWorker,nextTaskId,executionOptions});
  }catch(e){
   if(e instanceof ResumeWait)return {decision:"WAIT",reason:e.message,completed,checkpointId:checkpoint};
   throw e;
  }
  if(!outcome.executed)return {decision:outcome.pre.decision,reason:outcome.pre.reason,completed,checkpointId:checkpoint};
  completed.push({phaseId:phase.id||String(i+1),proof:outcome.result.proof});
  checkpoint=String(phase.checkpointId||checkpoint);
  if(typeof onCheckpoint==="function")await onCheckpoint({operationId,checkpointId:checkpoint,completed:completed.length,remaining:phases.length-completed.length});
  if(i<phases.length-1&&!outcome.post.dispatchAllowed)throw Error("R38_CONTINUATION_NOT_DISPATCHED");
 }
 if(typeof verifyProjectComplete!=="function")return {decision:"AWAITING_PROJECT_VERIFICATION",reason:"APPROVED_PHASES_COMPLETE_PROJECT_UNVERIFIED",completed,checkpointId:checkpoint};
 const verification=await verifyProjectComplete({operationId,checkpointId:checkpoint,completed});
 if(verification?.verified!==true)return {decision:"AWAITING_PROJECT_VERIFICATION",reason:"PROJECT_COMPLETION_NOT_VERIFIED",completed,checkpointId:checkpoint};
 return {decision:"VERIFIED_COMPLETE",reason:"WHOLE_PROJECT_VERIFIED",completed,checkpointId:checkpoint,verification};
}
