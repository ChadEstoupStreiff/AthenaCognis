import logging
import os
import traceback

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from controllers.citations.pdf_layout import render_page_png
from controllers.JobManager import JobAlreadyQueuedError
from controllers.SummarizeManager import SummarizeManager

router = APIRouter(prefix="/summarize", tags=["Summarize"])
logger = logging.getLogger(__name__)

HTTP_NOT_FOUND = 404
HTTP_UNPROCESSABLE = 422
PNG_MIME = "image/png"
PAGE_CACHE_HEADERS = {"Cache-Control": "private, max-age=300"}


@router.get("/health")
async def health() -> str:
    """
    Get the summary daemon health

    Returns:
        str: RUNNING when the daemon thread is alive, DEAD otherwise
    """
    return "RUNNING" if SummarizeManager.is_alive() else "DEAD"


@router.get("/running")
async def get_running_summarize():
    """
    Get the list of currently running summarization tasks.
    """
    try:
        return SummarizeManager.in_progress_file
    except Exception as e:
        logging.error(f"Error retrieving running summarization tasks: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving running summarization tasks: {str(e)}",
        )


@router.get("/get/{file:path}")
async def get_summarize(file: str):
    """
    Get the status of the summarization processing.
    """
    try:
        return SummarizeManager.get(file)
    except Exception as e:
        logging.error(f"Error retrieving summarization status for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving summarization status for {file}: {str(e)}",
        )


@router.get("/page/{file:path}")
async def get_cited_page(file: str, page: int = 0) -> Response:
    """
    Render one page of a PDF, the background of the citation highlights

    Args:
        file (str): PDF path
        page (int): 0-based page
    Returns:
        Response: PNG image
    Raises:
        HTTPException: 404 when the file or page is missing, 422 when the PDF is unreadable
    """
    if not os.path.exists(file):
        raise HTTPException(status_code=HTTP_NOT_FOUND, detail=f"File {file} does not exist.")
    try:
        png = await run_in_threadpool(render_page_png, file, page)
    except IndexError as error:
        raise HTTPException(status_code=HTTP_NOT_FOUND, detail=str(error)) from error
    except RuntimeError as error:
        logger.warning(f"Cannot render page {page} of {file}: {error}")
        raise HTTPException(status_code=HTTP_UNPROCESSABLE, detail=f"Cannot render {file}.") from error
    return Response(content=png, media_type=PNG_MIME, headers=PAGE_CACHE_HEADERS)


@router.get("/tasks/{file:path}")
async def get_summarize_task(file: str):
    """
    Get the summarization task details for a specific file.
    """
    try:
        return SummarizeManager.get_tasks(file)
    except Exception as e:
        logging.error(f"Error retrieving summarization task for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving summarization task for {file}: {str(e)}",
        )


@router.get("/tasks")
async def list_summarize_tasks():
    """
    List all summarization tasks.
    """
    try:
        return SummarizeManager.list_tasks()
    except Exception as e:
        logging.error(f"Error listing summarization tasks: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error listing summarization tasks: {str(e)}"
        )


@router.post("/ask/{file:path}")
async def launch_summarize(file: str):
    """
    Launch summarization processing for a specific file.
    """
    if not os.path.exists(file):
        raise HTTPException(status_code=404, detail=f"File {file} does not exist.")
    try:
        SummarizeManager.add_file_to_queue(file)
        return {"message": f"Summarization launched for {file}."}
    except JobAlreadyQueuedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logging.error(f"Error launching summarization for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error launching summarization for {file}: {str(e)}",
        )
