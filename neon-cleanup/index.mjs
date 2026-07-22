import { attachDatabasePool } from "@neon/functions";
import pg from "pg";

const pool = process.env.DATABASE_URL
  ? new pg.Pool({ connectionString: process.env.DATABASE_URL, max: 1 })
  : null;

if (pool) attachDatabasePool(pool);

const handler = {
  async fetch(request) {
    if (request.method !== "POST" || new URL(request.url).pathname !== "/") {
      return new Response(null, { status: 404 });
    }
    if (!request.headers.get("x-neon-trigger-invocation-id")) {
      return new Response(null, { status: 401 });
    }
    if (!pool) {
      return new Response(null, { status: 503 });
    }
    try {
      await pool.query(
        "DELETE FROM public.pending_credentials WHERE expires_at <= extract(epoch from now())",
      );
      console.info("Expired pending sign-in cleanup completed");
      return new Response(null, { status: 200 });
    } catch {
      console.error("Expired pending sign-in cleanup failed");
      return new Response(null, { status: 503 });
    }
  },
};

export default handler;
