# Social Studio workspace

Read [the project checkpoint](project-memory/STATUS.md) first. Use [plan.md](plan.md) for product scope and [IMPLEMENTATION.md](IMPLEMENTATION.md) for architecture, API and Figma links. Check current code before implementing a proposed contract.

## Iteration loop

1. Pick one unfinished vertical slice with an observable outcome. Read the relevant code, design and existing tests. Record the acceptance check in the checkpoint.
2. Implement the smallest complete path through the necessary UI, API, data and worker boundaries. If several agents are used, give each a file boundary and agree on contracts first.
3. Run the closest test and exercise the normal entry point. Record exact commands, meaningful results and any verification gap.
4. Update the checkpoint before ending the iteration or switching tools. Leave one reproducible next action. Recheck any claim in the checkpoint against current files before treating it as verified.

Use the project-scoped `social_studio_builder`, `social_studio_ui`, `social_studio_pipeline` and `social_studio_publishing` roles when requested. Do not edit files assigned to another active agent without coordinating.

## Shared memory

The checked-out files are the handoff between Codex and Claude Code. Keep secrets, session transcripts, uploaded paper text and account identifiers out of the checkpoint. Track decisions, commands, confirmed results and blockers there. A model or subscription change does not resolve an authentication, provider or tool-access blocker.

Use local fixtures and mock social publishing by default. Only send a real social post or make a change on an external repository when the user separately authorizes that action.
