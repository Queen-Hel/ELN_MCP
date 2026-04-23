"""Logging configuration for MCP server."""

import logging
import sys
from datetime import datetime


def setup_logging(log_file: str = None, level=logging.INFO):
    """
    Configure logging to avoid exposing sensitive data.
    
    Args:
        log_file: Optional file path for logging
        level: Logging level (default: INFO)
    """
    # Create logger
    logger = logging.getLogger("eln_mcp_server")
    logger.setLevel(level)
    
    # Remove existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Format: timestamp, level, message (NO sensitive data)
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # File handler (if specified)
    if log_file:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    
    return logger


def get_logger():
    """Get configured logger instance."""
    return logging.getLogger("eln_mcp_server")
