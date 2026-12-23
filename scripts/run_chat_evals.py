"""Re-export the evaluation runner for callers that import this CLI module."""

from app.chat_eval_runner import (
    BackendUnavailableError as BackendUnavailableError,
    DEFAULT_BASELINE_PATH as DEFAULT_BASELINE_PATH,
    DEFAULT_BASE_URL as DEFAULT_BASE_URL,
    DEFAULT_CASES_PATH as DEFAULT_CASES_PATH,
    DEFAULT_OUT_DIR as DEFAULT_OUT_DIR,
    DEFAULT_TIMEOUT as DEFAULT_TIMEOUT,
    RUN_VERSION as RUN_VERSION,
    RunnerConfigError as RunnerConfigError,
    build_backend_error_result as build_backend_error_result,
    build_baseline_index as build_baseline_index,
    build_case_index as build_case_index,
    build_chat_payload as build_chat_payload,
    build_run_filename as build_run_filename,
    build_run_payload as build_run_payload,
    compare_case_result as compare_case_result,
    comparison_value as comparison_value,
    extract_response_text as extract_response_text,
    load_baseline as load_baseline,
    load_cases as load_cases,
    load_json_file as load_json_file,
    main as main,
    normalize_chat_result as normalize_chat_result,
    parse_args as parse_args,
    preview_text as preview_text,
    print_summary as print_summary,
    repo_path as repo_path,
    request_case_result as request_case_result,
    run_chat_evals as run_chat_evals,
    summarize_results as summarize_results,
    validate_baseline_case_ids as validate_baseline_case_ids,
    write_run_file as write_run_file,
)


if __name__ == "__main__":
    raise SystemExit(main())
