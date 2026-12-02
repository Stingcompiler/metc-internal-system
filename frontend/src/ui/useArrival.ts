import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";

type Word<Flag extends string> = Partial<Record<Flag, boolean>>;

/**
 * The word a navigation brought with it, such as "saved" after a form: shown on
 * arrival, and only then.
 *
 * A browser keeps a history entry's state through a reload and a return, so a page
 * that read it straight from the location would repeat "saved" every time. The word
 * is taken out of the entry as soon as it is read and kept for this visit alone.
 */
export function useArrival<Flag extends string>(): Word<Flag> {
  const location = useLocation();
  const navigate = useNavigate();
  const brought = location.state as Word<Flag> | null;
  const [kept, setKept] = useState<{ path: string; word: Word<Flag> } | null>(null);

  if (brought && kept?.word !== brought) {
    setKept({ path: location.pathname, word: brought });
  } else if (!brought && kept && kept.path !== location.pathname) {
    // The same page now shows another record: the word was about the first one.
    setKept(null);
  }

  useEffect(() => {
    if (brought) {
      void navigate(
        { pathname: location.pathname, search: location.search, hash: location.hash },
        { replace: true, state: null },
      );
    }
  }, [brought, location.pathname, location.search, location.hash, navigate]);

  return brought ?? kept?.word ?? {};
}
