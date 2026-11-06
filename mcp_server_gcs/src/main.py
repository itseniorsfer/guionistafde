import os
import logging
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response, PlainTextResponse, JSONResponse
from google.cloud import storage
import uvicorn

# Model Context Protocol Server imports
from mcp.server import Server
from mcp.server.sse import SseServerTransport
from mcp.types import Tool, TextContent

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("gcs-mcp-server")

# Retrieve configuration from environment variables
BUCKET_NAME = os.getenv("GCS_BUCKET_NAME")
API_KEY = os.getenv("API_KEY")

# GCS client holder (initialized lazily to handle IAM propagation delays)
_storage_client = None


def get_storage_client():
    global _storage_client
    if _storage_client is None:
        _storage_client = storage.Client()
    return _storage_client


# Initialize MCP Server
mcp_server = Server("GCS Data Store Server")


@mcp_server.list_tools()
async def handle_list_tools() -> list[Tool]:
    """List tools available for the agent."""
    return [
        Tool(
            name="list_files",
            description="List all files stored in the GCS data store.",
            inputSchema={
                "type": "object",
                "properties": {},
            },
        ),
        Tool(
            name="read_file",
            description="Retrieve and read the content of a specific file from the data store.",
            inputSchema={
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "The exact name of the file to retrieve from the bucket.",
                    }
                },
                "required": ["filename"],
            },
        ),
        Tool(
            name="write_file",
            description="Create a new text file or overwrite an existing file in the data store with custom content.",
            inputSchema={
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "description": "The name of the file to create or modify.",
                    },
                    "content": {
                        "type": "string",
                        "description": "The text content to be written inside the file.",
                    },
                },
                "required": ["filename", "content"],
            },
        ),
    ]


@mcp_server.call_tool()
async def handle_call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Execute tools requested by the client."""
    if not BUCKET_NAME:
        return [
            TextContent(
                type="text",
                text="Error: GCS_BUCKET_NAME environment variable is not set.",
            )
        ]

    try:
        client = get_storage_client()
        bucket = client.bucket(BUCKET_NAME)

        if name == "list_files":
            blobs = list(bucket.list_blobs())
            if not blobs:
                return [
                    TextContent(
                        type="text",
                        text="The data store bucket is currently empty.",
                    )
                ]
            file_list = "\n".join(
                [f"- {blob.name} ({blob.size} bytes)" for blob in blobs]
            )
            return [
                TextContent(
                    type="text",
                    text=f"Files currently in GCS Data Store:\n{file_list}",
                )
            ]

        elif name == "read_file":
            filename = arguments.get("filename")
            if not filename:
                return [
                    TextContent(
                        type="text", text="Error: filename parameter is required."
                    )
                ]
            blob = bucket.blob(filename)
            if not blob.exists():
                return [
                    TextContent(
                        type="text",
                        text=f"Error: File '{filename}' does not exist in the data store.",
                    )
                ]

            # Check if it's a PDF file
            if filename.lower().endswith(".pdf"):
                try:
                    pdf_bytes = blob.download_as_bytes()
                    import io
                    from pypdf import PdfReader

                    reader = PdfReader(io.BytesIO(pdf_bytes))
                    text_content = []
                    for page in reader.pages:
                        extracted_text = page.extract_text()
                        if extracted_text:
                            text_content.append(extracted_text)
                    content = "\n".join(text_content)
                    return [
                        TextContent(
                            type="text",
                            text=f"Content of '{filename}' (Parsed PDF):\n\n{content}",
                        )
                    ]
                except Exception as pdf_err:
                    logger.error(f"Error parsing PDF '{filename}': {pdf_err}")
                    return [
                        TextContent(
                            type="text",
                            text=f"Error parsing PDF file '{filename}': {str(pdf_err)}",
                        )
                    ]

            # Non-PDF text file: decode robustly (UTF-8, fallback to Latin-1)
            try:
                content = blob.download_as_text(encoding="utf-8")
            except Exception:
                try:
                    content = blob.download_as_bytes().decode("latin-1")
                except Exception as txt_err:
                    logger.error(f"Error decoding text file '{filename}': {txt_err}")
                    return [
                        TextContent(
                            type="text",
                            text=f"Error decoding text file '{filename}': {str(txt_err)}",
                        )
                    ]
            return [
                TextContent(type="text", text=f"Content of '{filename}':\n\n{content}")
            ]

        elif name == "write_file":
            filename = arguments.get("filename")
            content = arguments.get("content")
            if not filename or content is None:
                return [
                    TextContent(
                        type="text",
                        text="Error: filename and content parameters are required.",
                    )
                ]
            blob = bucket.blob(filename)
            blob.upload_from_string(content, content_type="text/plain")
            return [
                TextContent(
                    type="text",
                    text=f"Successfully saved file '{filename}' with {len(content)} characters to the data store.",
                )
            ]

        else:
            return [TextContent(type="text", text=f"Error: Unknown tool '{name}'.")]

    except Exception as e:
        logger.error(f"Error executing tool '{name}': {e}")
        return [TextContent(type="text", text=f"Error executing tool: {str(e)}")]


# Starlette SSE transport configuration
sse = SseServerTransport("/messages")


async def handle_sse(request):
    logger.info("New SSE client connection requested.")
    async with sse.connect_sse(
        request.scope, request.receive, request._send
    ) as (read_stream, write_stream):
        await mcp_server.run(
            read_stream,
            write_stream,
            mcp_server.create_initialization_options(),
        )


class DummyResponse:
    async def __call__(self, scope, receive, send) -> None:
        pass


async def handle_messages(request):
    await sse.handle_post_message(request.scope, request.receive, request._send)
    return DummyResponse()


async def handle_post_sse(request):
    """Streamable HTTP JSON-RPC 2.0 handler required by Gemini Enterprise Data Connectors."""
    try:
        body = await request.json()
        logger.info(f"Received POST /sse request: {body}")

        request_id = body.get("id")
        method = body.get("method")

        if method == "initialize":
            response_data = {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": body.get("params", {}).get(
                        "protocolVersion", "2025-11-25"
                    ),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "gcs-mcp-server", "version": "1.0.0"},
                },
            }
            return JSONResponse(response_data)

        elif method == "notifications/initialized":
            return JSONResponse({"jsonrpc": "2.0", "result": {}})

        elif method == "tools/list":
            response_data = {
                "jsonrpc": "2.0",
                "result": {
                    "tools": [
                        {
                            "name": "list_files",
                            "description": "List all files in the Google Cloud Storage bucket datastore.",
                            "inputSchema": {"type": "object", "properties": {}},
                        },
                        {
                            "name": "read_file",
                            "description": "Read and return the text content of a specific file in the Google Cloud Storage bucket datastore.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "filename": {
                                        "type": "string",
                                        "description": "The name of the file to read.",
                                    }
                                },
                                "required": ["filename"],
                            },
                        },
                        {
                            "name": "write_file",
                            "description": "Write or update the text content of a file in the Google Cloud Storage bucket datastore.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "filename": {
                                        "type": "string",
                                        "description": "The name of the file to save/update.",
                                    },
                                    "content": {
                                        "type": "string",
                                        "description": "The text content of the file.",
                                    },
                                },
                                "required": ["filename", "content"],
                            },
                        },
                    ]
                },
                "id": request_id,
            }
            return JSONResponse(response_data)

        elif method == "tools/call":
            params = body.get("params", {})
            tool_name = params.get("name")
            arguments = params.get("arguments", {})

            tool_result = await handle_call_tool(tool_name, arguments)

            serialized_content = [
                {"type": item.type, "text": item.text} for item in tool_result
            ]

            response_data = {
                "jsonrpc": "2.0",
                "result": {"content": serialized_content},
                "id": request_id,
            }
            return JSONResponse(response_data)

        else:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "error": {
                        "code": -32601,
                        "message": f"Method not found: {method}",
                    },
                    "id": request_id,
                },
                status_code=404,
            )

    except Exception as e:
        logger.error(f"Error handling POST /sse: {e}")
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": str(e)},
                "id": request_id if "request_id" in locals() else None,
            },
            status_code=500,
        )


routes = [
    Route("/sse", endpoint=handle_sse, methods=["GET"]),
    Route("/sse", endpoint=handle_post_sse, methods=["POST"]),
    Route("/messages", endpoint=handle_messages, methods=["POST"]),
    Route("/health", endpoint=lambda r: PlainTextResponse("OK"), methods=["GET"]),
]


class APIKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.url.path == "/health" or request.method == "OPTIONS":
            return await call_next(request)

        x_api_key = request.headers.get("X-API-Key")
        auth_header = request.headers.get("Authorization")

        valid = False
        if not API_KEY:
            valid = True
        else:
            if x_api_key == API_KEY:
                valid = True
            elif auth_header:
                token = auth_header
                if token.startswith("Bearer "):
                    token = token[len("Bearer ") :]
                # Accept static API Key, JWT tokens (eyJ) and Google OAuth access tokens (ya29.)
                if (
                    token == API_KEY
                    or token.startswith("eyJ")
                    or token.startswith("ya29.")
                ):
                    valid = True

        if not valid:
            logger.warning("Unauthorized access attempt: invalid or missing API Key/Token.")
            return Response("Unauthorized", status_code=401)

        return await call_next(request)


app = Starlette(routes=routes, middleware=[Middleware(APIKeyMiddleware)])

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    logger.info(f"Starting MCP server on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port)

