// No transport work starts until this gate resolves true.
export function sendDelay(seconds: number, tick: (remaining: number) => void) {
  let remaining = Math.max(0, Math.ceil(seconds || 0));
  let timer: ReturnType<typeof setInterval> | undefined;
  let settle!: (send: boolean) => void;
  const ready = new Promise<boolean>(resolve => { settle = resolve; });
  if (remaining > 0) {
    tick(remaining);
    timer = setInterval(() => {
      if (--remaining > 0) tick(remaining);
      else {
        clearInterval(timer);
        settle(true);
      }
    }, 1000);
  } else settle(true);
  return { ready, cancel() { clearInterval(timer); settle(false); } };
}
