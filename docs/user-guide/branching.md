# Working in Branches

[netbox-branching](https://github.com/netboxlabs/netbox-branching) is
optional. When it is installed, pathways objects can be edited in a branch
and merged, reverted and synced like any other NetBox object. The tested
release is 1.2.5.

- **Routes belong to their branch.** The route planner and **Find Route** see
  the pathways of the active branch only, including ones drawn a moment ago.
- **Attached structures are kept current.** Which structure each pathway end
  belongs to (see [How Pathway Ends Attach](attachment.md)) is recomputed
  during a merge, revert or sync. There is no need to run
  `reanchor_pathways` afterwards.

## Checks during a revert or a squash merge

A revert undoes the newest change first, and a squash merge applies one net
change per object. Either can put a pathway in place before the structure it
hangs from, or route a cable before its terminations exist. In these two
operations, two checks wait until every change is applied:

- each pathway end sits on its structure or junction;
- a routed cable has both an A and a B termination.

If one still fails then, the whole operation is rolled back and the message
names the pathway or cable segment. This typically means that main has changed
since the branch was made -- for example, a structure moved in main while its
pathway was redrawn in the branch. Everyday edits, iterative merges and syncs
are checked change by change as before.

Deferring needs netbox-branching 1.2.2 or later. With an older release these
checks run on each change, and a revert or squash merge can be refused because
of the order alone.

## Known limits

- A squash merge fails when cable segments traded sequence numbers with each
  other in the branch. Use an iterative merge for that branch.
- An iterative revert of a branch that deleted a cable fails in NetBox itself,
  because its interfaces are validated before the cable is back.
