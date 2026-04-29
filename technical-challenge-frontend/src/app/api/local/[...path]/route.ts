import { proxyRequest } from "@/lib/proxy";

export const dynamic = "force-dynamic";

type SegmentData = {
  params: Promise<{
    path: string[];
  }>;
};

async function handle(request: Request, segmentData: SegmentData) {
  const { path } = await segmentData.params;
  return proxyRequest({
    baseUrl: process.env.LOCAL_API_BASE_URL,
    path,
    request,
  });
}

export async function GET(request: Request, segmentData: SegmentData) {
  return handle(request, segmentData);
}

export async function POST(request: Request, segmentData: SegmentData) {
  return handle(request, segmentData);
}

export async function PATCH(request: Request, segmentData: SegmentData) {
  return handle(request, segmentData);
}

export async function DELETE(request: Request, segmentData: SegmentData) {
  return handle(request, segmentData);
}
