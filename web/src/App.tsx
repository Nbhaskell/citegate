import { useEffect, useState } from "react";

import { api, SESSION_ENDED } from "./api/client";
import { useRoute } from "./lib/router";
import Keys from "./pages/Keys";
import LoadTests from "./pages/LoadTests";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import RequestDetail from "./pages/RequestDetail";
import Requests from "./pages/Requests";
import Routes from "./pages/Routes";
import Shell from "./shell/Shell";
import EmptyState from "./ui/EmptyState";
import Skeleton from "./ui/Skeleton";
import { ToastProvider } from "./ui/Toast";

/** Login first; then the shell and one screen per route. */
export default function App() {
  const [admin, setAdmin] = useState<boolean | undefined>(undefined); // undefined: checking
  const [ended, setEnded] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.session(controller.signal).then(
      () => setAdmin(true),
      () => {
        if (!controller.signal.aborted) setAdmin(false);
      },
    );
    const onEnded = () => {
      setAdmin((before) => {
        if (before) setEnded(true);
        return false;
      });
    };
    window.addEventListener(SESSION_ENDED, onEnded);
    return () => {
      controller.abort();
      window.removeEventListener(SESSION_ENDED, onEnded);
    };
  }, []);

  if (admin === undefined) return <Skeleton rows={2} label="Starting" />;
  if (!admin) {
    return (
      <Login
        ended={ended}
        onLogin={() => {
          setEnded(false);
          setAdmin(true);
        }}
      />
    );
  }
  return (
    <ToastProvider>
      <Shell onLogout={() => setAdmin(false)}>
        <Screen />
      </Shell>
    </ToastProvider>
  );
}

function Screen() {
  const route = useRoute();
  switch (route.name) {
    case "overview":
      return <Overview />;
    case "requests":
      return <Requests />;
    case "request":
      return <RequestDetail id={route.id} />;
    case "keys":
      return <Keys />;
    case "routes":
      return <Routes />;
    case "loadtests":
      return <LoadTests />;
    default:
      return (
        <EmptyState title="Page not found">
          That address does not exist. <a href="#/">Go to the overview</a>.
        </EmptyState>
      );
  }
}
