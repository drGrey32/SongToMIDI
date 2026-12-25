"""Tests that make a home folder, a program folder or a shell script of Linux. On a Mac and on Windows, .github/workflows/computers.yml
installs SongToMIDI for real instead."""
import sys

import pytest

MAC = {"test_where_everything_goes", "test_a_first_install", "test_use_graphics_card_starts_the_installer_with_gpu",
       "test_a_first_install_tells_where_the_icon_is_and_an_update_does_not", "test_the_log_does_not_have_the_name_of_the_user",
       "test_install_update_starts_the_installer_and_quits", "test_the_installer_waits_for_this_command",
       "test_a_large_request_that_is_refused_does_not_break_the_next_one"}
WINDOWS = {"test_a_first_install", "test_an_update_replaces_the_program_files_only", "test_an_older_download_does_not_replace_a_newer_installation",
           "test_a_failed_copy_leaves_the_old_program", "test_a_failed_update_is_reported_to_the_app", "test_the_scripts_are_valid",
           "test_the_downloaded_folder_starts_the_installed_copy_at_once", "test_a_graphics_card_setup_to_try_again_stops_the_quick_start",
           "test_songtomidi_home_must_be_a_safe_folder", "test_an_update_never_installs_an_older_version",
           "test_a_first_install_tells_where_the_icon_is_and_an_update_does_not",
           "test_an_old_download_that_starts_two_times_repairs_the_installed_version",
           "test_the_log_does_not_have_the_name_of_the_user", "test_a_terminal_program_that_hands_over_is_not_a_failure",
           "test_an_unexpected_problem_is_tried_again_once", "test_a_folder_name_that_is_not_possible",
           "test_a_large_request_that_is_refused_does_not_break_the_next_one"}


def pytest_collection_modifyitems(items):
    names = {"darwin": MAC, "win32": WINDOWS}.get(sys.platform, set())
    for item in items:
        if item.originalname in names:
            item.add_marker(pytest.mark.skip(reason="it uses the folders or the scripts of Linux"))
