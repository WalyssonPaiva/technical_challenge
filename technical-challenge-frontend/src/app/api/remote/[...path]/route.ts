import { proxyRequest } from "@/lib/proxy";

export const dynamic = "force-dynamic";

type SegmentData = {
  params: Promise<{
    path: string[];
  }>;
};

async function handle(request: Request, segmentData: SegmentData) {
  const { path } = await segmentData.params;
  const token = process.env.MOCK_API_BEARER_TOKEN;

  return proxyRequest({
    baseUrl: process.env.MOCK_API_BASE_URL,
    path,
    request,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    retryAttempts: 3,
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
