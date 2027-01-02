import { count } from './format';
import { Note } from './ui';

/** Some files are too sensitive for anyone but an admin to send. Says so before the button is pressed, and what to do. */
export function ApprovalNote({ files, admin }: { files: number; admin: boolean }) {
  const which = files === 1 ? '1 file looks sensitive' : `${count(files)} files look sensitive`;
  return <Note tone="info">{admin ? `${which}. Approving this plan approves ${files === 1 ? 'it' : 'them'} too.` : `${which}, so an owner or admin has to approve this plan. It is kept: they can open it under Moves.`}</Note>;
}
