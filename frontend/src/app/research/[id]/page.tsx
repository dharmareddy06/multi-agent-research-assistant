import { SourceExplorer } from "@/components/research/source-explorer";

export default async function Page({ params }: PageProps<"/research/[id]">) {
  const { id } = await params;
  return <SourceExplorer key={id} id={id} />;
}
