# REMEMBER: this is python 2.7
from __future__ import print_function

import os
import shutil
import sys
import traceback

import scriptengine  # type: ignore

from communication_import_export import export_communication
from entrypoint import (
    find_application,
    find_communication,
    get_device_entrypoints,
    get_library_entrypoints,
    get_src_folder,
    is_library_project,
)
from import_export import OBJECT_TYPE_TO_EXPORT_FUNCTION
from object_type import get_object_type
from util import *


def export_child(child_obj, parent_obj, parent_folder_path):
    child_obj_type = get_object_type(child_obj)
    export_fn = OBJECT_TYPE_TO_EXPORT_FUNCTION.get(child_obj_type)
    if export_fn is not None:
        export_fn(child_obj, parent_obj, parent_folder_path, export_child)


try:
    print_python_version()
    assert_project_open()

    src_folder = get_src_folder(scriptengine.projects.primary)
    print("Writing to: " + src_folder)

    if os.path.exists(src_folder):
        print("Removing previous export folder: " + src_folder)
        shutil.rmtree(src_folder)
    os.mkdir(src_folder)

    project = scriptengine.projects.primary
    if is_library_project(project):
        # A library has no Device/Application layer. Its exportable POUs,
        # DUTs, GVLs and folders live directly in the project's POU pool.
        for child_obj in get_library_entrypoints(project):
            export_child(child_obj, project, src_folder)
    else:
        for device_obj in get_device_entrypoints(project):
            device_folder = os.path.join(src_folder, device_obj.get_name())
            os.mkdir(device_folder)

            application = find_application(device_obj)
            application_folder = os.path.join(device_folder, "application")
            os.mkdir(application_folder)

            for child_obj in application.get_children():
                export_child(child_obj, application, application_folder)

            communication = find_communication(device_obj)
            export_communication(communication, device_folder)
except Exception:
    traceback.print_exc(file=sys.stdout)
    raise

print("Done!")
