# API Meijer Endpoint Extraction Tools

This directory contains tools for extracting `api.meijer.com` endpoints from mitmproxy logs.

> **Note**: This directory has been merged with the `scripts/` directory to create a unified `tools/` directory containing both analysis tools and production scripts.

## Overview

These tools:

1. **Extract** all `api.meijer.com` endpoints from mitmproxy logs
2. **Analyze** endpoint patterns, methods, and usage
3. **Generate** JSON reports of discovered endpoints

## Tools Included

### `extract_api_meijer_endpoints.py`

**Purpose**: Extracts `api.meijer.com` endpoints from mitmproxy logs

**Features**:

- Analyzes mitmproxy binary logs or fallback text analysis
- Extracts HTTP methods, headers, and response patterns
- Categorizes endpoints by functionality
- Creates comprehensive JSON reports

**Usage**:

```bash
python extract_api_meijer_endpoints.py <log_file> [output_dir]
```

**Example**:

```bash
python extract_api_meijer_endpoints.py meijer.log output/
```

## Quick Start

### Prerequisites

- Python 3.7+
- Virtual environment activated (`source venv/bin/activate`)
- mitmproxy logs containing `api.meijer.com` calls

### Extract Endpoints

```bash
cd tools/
python extract_api_meijer_endpoints.py ../meijer.log output/
```

This will generate:

- `api_meijer_endpoints_YYYYMMDD_HHMMSS.json` - Comprehensive endpoint data

## Output Files

- **JSON Report**: Complete endpoint data with methods, headers, and samples
- **Categories**: Endpoints organized by functionality

## Endpoint Categories

The tools automatically categorize endpoints into:

- **Authentication**: Login, tokens, OAuth flows
- **Cart & Shopping**: Cart operations, checkout, shopping lists
- **Products & Search**: Product lookup, UPC search, recommendations
- **mPerks & Loyalty**: Rewards, points, loyalty programs
- **Stores & Locations**: Store information, location services
- **Fulfillment**: Pickup, delivery, reservation slots
- **User Profile**: Customer accounts, profiles, preferences
- **Other**: Miscellaneous endpoints

## Configuration Options

- **Log File Format**: Supports mitmproxy binary logs and text logs
- **Fallback Analysis**: Works even without mitmproxy libraries
- **Output Directory**: Customizable output location
- **Sample Limits**: Configurable number of request/response samples

## Advanced Usage

### Custom Endpoint Filtering

Modify the `_is_api_meijer_endpoint()` method in `extract_api_meijer_endpoints.py` to filter specific endpoints:

```python
def _is_api_meijer_endpoint(self, url: str) -> bool:
    """Custom filtering logic."""
    if 'api.meijer.com' not in url.lower():
        return False

    # Add custom filters
    if '/internal/' in url.lower():
        return False  # Skip internal endpoints

    return True
```

### Batch Processing

Process multiple log files:

```bash
for log_file in logs/*.log; do
    python extract_api_meijer_endpoints.py "$log_file" "output/$(basename "$log_file" .log)/"
done
```

## Monitoring & Maintenance

### Regular Updates

- Run extraction weekly to discover new endpoints
- Monitor for deprecated or changed endpoints

### Performance Considerations

- Large log files may take time to process
- Consider log rotation and archiving
- Monitor memory usage during extraction

## Troubleshooting

### Common Issues

**"mitmproxy not available" warning**

- Install mitmproxy: `pip install mitmproxy`
- Or use fallback text analysis mode

**"No new endpoints found"**

- Check if log file contains api.meijer.com calls
- Verify log file format and encoding

### Debug Mode

Enable detailed logging:

```python
logging.basicConfig(level=logging.DEBUG)
```

### Validation

Verify extracted endpoints:

```bash
python -m json.tool output/api_meijer_endpoints_*.json | head -50
```

## Integration with Existing Tools

These tools integrate with the existing Meijer analysis ecosystem:

- **TOOLS.md**: Comprehensive documentation of all tools
- **Existing Extractors**: Builds on patterns from other endpoint extractors
- **Reports**: Generates compatible JSON reports for further analysis

## Contributing

To extend these tools:

1. **Add New Categories**: Modify `categorize_endpoints()` method
2. **Custom Headers**: Extend header extraction logic
3. **Validation**: Add endpoint validation rules
4. **Testing**: Create test cases for new functionality

## Related Documentation

- [TOOLS.md](../TOOLS.md) - Complete tools documentation
- [API Implementation Plan](../ENDPOINT_IMPLEMENTATION_PLAN.md) - Overall API strategy

---

**Last Updated**: December 19, 2024
**Tools Version**: 1.0.0
**Compatibility**: Python 3.7+, mitmproxy 8.0+
