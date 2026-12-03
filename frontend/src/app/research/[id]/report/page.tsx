import { ReportView } from "@/components/reports/report-view";

export default async function Page({ params }: PageProps<"/research/[id]/report">) {
  const { id } = await params;
  return <ReportView key={id} id={id} />;
}
