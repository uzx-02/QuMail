export async function sendConfirmed(
  dispatch: () => Promise<{ id: string }>,
  refresh: () => Promise<unknown>,
) {
  const receipt = await dispatch();
  if (!receipt?.id) throw new Error('Send unconfirmed. Check Sent before retrying.');
  // Refresh is independent of Gmail accepting the message.
  void Promise.resolve().then(refresh).catch(() => {});
}
