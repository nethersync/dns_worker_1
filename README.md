# DNS Worker

A FastAPI-based DNS management worker that handles DNS record updates for various providers.

## Development

### Regular development (console output only)
```bash
poetry run poe dev
# or
poetry run uvicorn src.main:app --reload
```

### Development with logging to file
```bash
# Save both console output and logs to dns_worker.log
poetry run poe dev-with-logs

# Or manually with any command:
poetry run uvicorn src.main:app --reload 2>&1 | tee -a dns_worker.log
```

### Simple command-line logging
```bash
# Append all output to log file while showing on console
your-command 2>&1 | tee -a dns_worker.log

# Save only to log file (no console output)
your-command 2>&1 >> dns_worker.log

# Save to log file with timestamps
your-command 2>&1 | while read line; do echo "$(date '+%Y-%m-%d %H:%M:%S') $line" >> dns_worker.log; done
```

## Logging

The application uses comprehensive logging that writes to both console and `dns_worker.log` file in the project root. Log files are automatically rotated when they exceed 10MB.

- Application logs: Structured logging with timestamps, function names, and context
- All log files (`*.log`) are excluded from git via `.gitignore`
- Log level can be controlled via `LOG_LEVEL` environment variable

## Environment Variables

```bash
# Logging Configuration
LOG_LEVEL=INFO                    # DEBUG, INFO, WARNING, ERROR, CRITICAL
LOG_FILE=dns_worker.log          # Path to log file
LOG_MAX_FILE_SIZE=10485760       # Maximum log file size in bytes (10MB)
LOG_BACKUP_COUNT=5               # Number of backup log files to keep
LOG_ENABLE_CONSOLE=true          # Enable console logging
LOG_ENABLE_FILE=true             # Enable file logging

# Application Configuration
STARKNET_PRIVATE_KEY=your_key
STARKNET_ADDRESS=your_address
HUB_API_URL=https://your-hub-api-url.com
HUB_API_TIMEOUT=10
```
