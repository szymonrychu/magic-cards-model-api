import { HistoryPage } from "./HistoryPage";
import { StatsPage } from "./StatsPage";

export default function PastPages({ page }: { page: "history" | "past" }) {
  return page === "past" ? <StatsPage /> : <HistoryPage />;
}
