import React, { createContext, useCallback, useContext, useState } from "react";

export interface TopBarParticipantItem {
  category: string;
  netCr: number | null;
  period: string;
}

interface TopBarTelemetryContextValue {
  participants: TopBarParticipantItem[] | null;
  setParticipants: (items: TopBarParticipantItem[] | null) => void;
}

const TopBarTelemetryContext = createContext<TopBarTelemetryContextValue>({
  participants: null,
  setParticipants: () => {},
});

function participantsEqual(
  a: TopBarParticipantItem[] | null,
  b: TopBarParticipantItem[] | null
): boolean {
  if (a === b) return true;
  if (!a || !b || a.length !== b.length) return false;
  return a.every(
    (item, idx) =>
      item.category === b[idx].category &&
      item.netCr === b[idx].netCr &&
      item.period === b[idx].period
  );
}

export const TopBarTelemetryProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [participants, setParticipantsState] = useState<TopBarParticipantItem[] | null>(null);

  const setParticipants = useCallback((items: TopBarParticipantItem[] | null) => {
    setParticipantsState((prev) => (participantsEqual(prev, items) ? prev : items));
  }, []);

  return (
    <TopBarTelemetryContext.Provider value={{ participants, setParticipants }}>
      {children}
    </TopBarTelemetryContext.Provider>
  );
};

export function useTopBarTelemetry() {
  return useContext(TopBarTelemetryContext);
}
