import ckan.plugins as plugins
import ckan.plugins.toolkit as toolkit
import ckan.logic as logic
import ckan.model as model
from ckan.model import User
from ckan.common import _, g, current_user, request as ckan_request
import ckan.lib.base as base
from ckan.logic.auth import get_resource_object
from ckan.logic.auth.get import package_show
from ckan.plugins.toolkit import config
import ckan.authz as authz
from ckanext.datagov_inventory import action, cli, user_activity
from ckanext.datajson.blueprint import get_packages
from ckanext.datajson.package2pod import Package2Pod
from ckanext.datajson.helpers import get_export_map_json

from flask import Blueprint, redirect, session, Response
from datetime import datetime, timezone
import logging
import re
from urllib.parse import quote

log = logging.getLogger(__name__)
pusher = Blueprint('datagov_inventory', __name__)


@toolkit.auth_allow_anonymous_access
@toolkit.chained_auth_function
def restrict_anon_access(next_auth, context, data_dict):
    if context["user"]:
        return next_auth(context, data_dict)
    else:
        return {'success': False}

# Comes from
# https://github.com/ckan/ckan/blob/master/ckan/logic/auth/get.py#L129-L145
# Anonymous users rely on public/private package info to have access
# CKAN users utilize normal process


@toolkit.auth_allow_anonymous_access
def inventory_resource_show(context, data_dict):
    model = context['model']
    user = User.by_name(context.get('user'))
    resource = get_resource_object(context, data_dict)

    # check authentication against package
    pkg = model.Package.get(resource.package_id)
    if not pkg:
        raise logic.NotFound(_('No package found for this resource,'
                               ' cannot check auth.'))

    if resource.state == 'deleted' or pkg.state == 'deleted':
        raise logic.NotFound(_('Resource was not found.'))

    if user is None:
        if pkg.private or pkg.state != 'active' or resource.state != 'active':
            return {'success': False}
        else:
            return {'success': True}
    else:
        pkg_dict = {'id': pkg.id}
        authorized = authz.is_authorized('package_show', context, pkg_dict) \
            .get('success')

        if not authorized:
            return {'success': False,
                    'msg': _('User %s not authorized to read resource %s')
                    % (user, resource.id)}
        else:
            return {'success': True}


@toolkit.auth_allow_anonymous_access
def inventory_package_show(context, data_dict):
    model = context['model']
    user = User.by_name(context.get('user'))
    pkg = model.Package.get(data_dict.get('id', None))

    # package_show appears to be needed to download package resources.
    # but we dont want direct package_show call open to anonymous user.
    # only for download url matching /dataset/*/resource/*/download/*
    url_pattern = r"^/dataset/[0-9a-f-]{36}/resource/[0-9a-f-]{36}/download/.*"
    re_pattern = re.compile(url_pattern)
    if user is None:
        if not pkg.private and re_pattern.match(ckan_request.full_path):
            return {'success': True}
        else:
            return {'success': False}
    else:
        return package_show(context, data_dict)


def user_org_roles(context, data_dict):
    if authz.is_sysadmin(context.get('user')):
        return {'success': True}
    return {'success': False}


def create_inventory_user(context, data_dict):
    user = context.get('user')
    if not user:
        return {
            'success': False,
            'msg': (
                'Action create_inventory_user requires '
                'an authenticated user'
            )
        }
    if authz.is_sysadmin(user):
        return {'success': True}
    return {
        'success': False,
        'msg': 'Only sysadmins can create inventory users'
    }


def soft_delete_user(context, data_dict):
    return {'success': authz.is_sysadmin(context.get('user'))}


def reactivate_user(context, data_dict):
    user = context.get('user')
    if not user:
        return {
            'success': False,
            'msg': 'Action reactivate_user requires an authenticated user'
        }
    if authz.is_sysadmin(user):
        return {'success': True}
    return {
        'success': False,
        'msg': 'Only sysadmins can reactivate users'
    }


class Datagov_IauthfunctionsPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IResourceController, inherit=True)
    plugins.implements(plugins.ITemplateHelpers)

    def get_auth_functions(self):
        return {'format_autocomplete': restrict_anon_access,
                'group_list': restrict_anon_access,
                'license_list': restrict_anon_access,
                'member_roles_list': restrict_anon_access,
                'organization_list': restrict_anon_access,
                'package_list': restrict_anon_access,
                'package_search': restrict_anon_access,
                'package_show': inventory_package_show,
                'resource_show': inventory_resource_show,
                'tag_list': restrict_anon_access,
                'tag_show': restrict_anon_access,
                'task_status_show': restrict_anon_access,
                'user_list': restrict_anon_access,
                'user_org_roles': user_org_roles,
                'create_inventory_user': create_inventory_user,
                'soft_delete_user': soft_delete_user,
                'reactivate_user': reactivate_user,
                'user_show': restrict_anon_access,
                'vocabulary_list': restrict_anon_access,
                'vocabulary_show': restrict_anon_access,
                }

    def get_actions(self):
        return {
            'package_create': action.package_create,
            'user_org_roles': action.user_org_roles,
            'create_inventory_user': action.create_inventory_user,
            'soft_delete_user': action.soft_delete_user,
            'reactivate_user': action.reactivate_user,
        }

    # IClick
    def get_commands(self):
        return [
            cli.delete_inactive_users,
            cli.soft_delete_user,
            cli.reactivate_user,
        ]

    # ITemplateHelpers
    def get_helpers(self):
        return {
            'datagov_inventory_reactivated_at': user_reactivated_at,
            'datagov_inventory_deleted_organization_members': (
                deleted_organization_members
            ),
        }

    # IConfigDeclaration
    def declare_config_options(self, declaration, key):
        declaration.declare(
            key.ckanext.datagov_inventory.inactivity_days,
            None,
        ).set_description(
            'Number of inactive days before an account is soft-deleted.'
        )
        declaration.declare(
            key.ckanext.datagov_inventory.inactivity_warning_days,
            None,
        ).set_description(
            'Number of days before locking to send the warning email.'
        )

    # render our custom 403 template
    def update_config(self, config):
        toolkit.add_template_directory(config, 'templates')
        toolkit.add_public_directory(config, 'public')
        toolkit.add_resource('fanstatic', 'datagov_inventory')

    # IBlueprint
    def get_blueprint(self):
        return pusher

    def after_resource_create(self, context, resource):
        _touch_dataset_modified(context, resource['package_id'])

    def after_resource_update(self, context, resource):
        _touch_dataset_modified(context, resource['package_id'])

    def before_resource_delete(self, context, resource, resources):
        resource_id = resource.get('id')
        for existing_resource in resources:
            if existing_resource.get('id') == resource_id:
                context['datagov_inventory_package_id'] = (
                    existing_resource['package_id']
                )
                break

    def after_resource_delete(self, context, resources):
        package_id = context.pop('datagov_inventory_package_id', None)
        if package_id:
            _touch_dataset_modified(context, package_id)


def _touch_dataset_modified(context, package_id):
    """update dataset exported modified date (for any resource change)."""
    modified = datetime.now(timezone.utc).isoformat(
        timespec='milliseconds'
    ).replace('+00:00', 'Z')
    toolkit.get_action('package_patch')(
        context,
        {'id': package_id, 'modified': modified}
    )


def user_reactivated_at(user_id):
    user = model.User.get(user_id)
    if not user:
        return None

    try:
        return user_activity.get_reactivated_at(user)
    except (TypeError, ValueError):
        log.warning('Invalid reactivated_at timestamp for user %s', user_id)
        return None


def deleted_organization_members(organization_id):
    """Return deleted users whose organization membership is still active."""
    organization = model.Group.get(organization_id)
    if not organization:
        return []

    memberships = (
        model.Session.query(model.Member, model.User)
        .join(model.User, model.User.id == model.Member.table_id)
        .filter(model.Member.group_id == organization.id)
        .filter(model.Member.table_name == 'user')
        .filter(model.Member.state == model.State.ACTIVE)
        .filter(model.User.state == model.State.DELETED)
        .order_by(model.User.name)
        .all()
    )
    roles = authz.roles_trans()
    return [
        (user.id, 'user', roles.get(membership.capacity,
                                    membership.capacity))
        for membership, user in memberships
    ]


def redirect_homepage():
    if current_user.is_authenticated or g.user:
        CKAN_SITE_URL = config.get("ckan.site_url")
        return redirect(CKAN_SITE_URL + '/dataset/', code=302)
    else:
        return base.render(u'error/anonymous.html')


pusher.add_url_rule('/', view_func=redirect_homepage)


def user_org_roles_table():
    return base.render(
        u'user_org_roles_table.html',
        {'sections': user_org_roles_table_sections(_user_management_users()),
         'page_title': _('User Roles in Organizations'),
         'show_user_tools': True}
    )


def deleted_users_table():
    return base.render(
        u'user_org_roles_table.html',
        {'sections': [deleted_users_table_section(_user_management_users())],
         'page_title': _('Deleted Users'),
         'show_user_tools': False}
    )


def _user_management_users():
    context = {
        'model': model,
        'ignore_auth': False,
        'user': g.user,
    }
    try:
        return toolkit.get_action('user_org_roles')(context, {})
    except logic.NotAuthorized:
        toolkit.abort(403, _('Not authorized to list user organization roles'))


pusher.add_url_rule(
    '/user/user-org-roles',
    view_func=user_org_roles_table,
    methods=['GET']
)

pusher.add_url_rule(
    '/user/deleted-users',
    view_func=deleted_users_table,
    methods=['GET']
)


def create_user_form():
    from flask import request as flask_request
    import ckan.lib.helpers as h

    if flask_request.method == 'POST':
        context = {
            'model': model,
            'user': g.user,
        }

        username = flask_request.form.get('username', '').strip()
        email = flask_request.form.get('email', '').strip()

        try:
            user = toolkit.get_action('create_inventory_user')(
                context,
                {'name': username, 'email': email}
            )
            user_url = h.url_for('user.read', id=user['name'])
            h.flash_success(
                _('User <a href="{0}">{1}</a> created successfully').format(
                    user_url, user['name']
                ),
                allow_html=True
            )
            return redirect('/user/user-org-roles')
        except logic.ValidationError as e:
            error_messages = []
            for field, errors in e.error_dict.items():
                for error in errors:
                    # Special handling for duplicate username errors
                    if field == 'name' and 'not available' in error.lower():
                        user_url = h.url_for('user.read', id=username)
                        msg = (
                            'Existing username <a href="{0}">{1}</a> '
                            'is already in use. Please choose another.'
                        )
                        error_messages.append(msg.format(user_url, username))
                    else:
                        error_messages.append('{0}: {1}'.format(field, error))
            h.flash_error('; '.join(error_messages), allow_html=True)
        except logic.NotAuthorized:
            h.flash_error(_('Not authorized to create users'))
        except Exception as e:
            log.error('Error creating user: %s', str(e))
            h.flash_error(_('Error creating user: {0}').format(str(e)))

    return redirect('/user/user-org-roles')


pusher.add_url_rule(
    '/user/create-user',
    'create_user_form',
    view_func=create_user_form,
    methods=['POST']
)


def soft_delete_user_form(user_id):
    import ckan.lib.helpers as h

    context = {
        'model': model,
        'user': g.user,
    }

    try:
        user = toolkit.get_action('soft_delete_user')(
            context,
            {'id': user_id}
        )
        user_url = h.url_for('user.read', id=user['name'])
        h.flash_success(
            _('User <a href="{0}">{1}</a> deleted successfully{2}')
            .format(
                user_url, user['name'], _('; user notified via email')
            ),
            allow_html=True
        )
    except logic.ValidationError as e:
        h.flash_error('; '.join(
            '{}: {}'.format(field, error)
            for field, errors in e.error_dict.items()
            for error in errors
        ))
    except logic.NotAuthorized:
        h.flash_error(_('Not authorized to delete users'))
    except logic.NotFound:
        h.flash_error(_('User not found'))
    except Exception as e:
        log.error('Error deleting user: %s', str(e))
        h.flash_error(_('Error deleting user: {0}').format(str(e)))

    return redirect(_user_management_redirect('/user/user-org-roles'))


pusher.add_url_rule(
    '/user/soft-delete/<user_id>',
    'soft_delete_user_form',
    view_func=soft_delete_user_form,
    methods=['POST']
)


def reactivate_user_form(user_id):
    import ckan.lib.helpers as h

    context = {
        'model': model,
        'user': g.user,
    }

    try:
        user = toolkit.get_action('reactivate_user')(
            context,
            {'id': user_id}
        )
        user_url = h.url_for('user.read', id=user['name'])
        h.flash_success(
            _('User <a href="{0}">{1}</a> reactivated successfully{2}')
            .format(
                user_url, user['name'], _('; user notified via email')
            ),
            allow_html=True
        )
    except logic.ValidationError as e:
        error_messages = []
        for field, errors in e.error_dict.items():
            for error in errors:
                error_messages.append('{0}: {1}'.format(field, error))
        h.flash_error('; '.join(error_messages))
    except logic.NotAuthorized:
        h.flash_error(_('Not authorized to reactivate users'))
    except logic.NotFound:
        h.flash_error(_('User not found'))
    except Exception as e:
        log.error('Error reactivating user: %s', str(e))
        h.flash_error(_('Error reactivating user: {0}').format(str(e)))

    return redirect(_user_management_redirect('/user/deleted-users'))


def _user_management_redirect(default):
    return_to = ckan_request.args.get('return_to')
    if return_to and (
        return_to.startswith('/organization/manage_members/')
        or return_to.startswith('/user/')
    ):
        return return_to
    return default


pusher.add_url_rule(
    '/user/reactivate/<user_id>',
    'reactivate_user_form',
    view_func=reactivate_user_form,
    methods=['POST']
)


def generate_dcat_v3(org_id):
    try:
        from ckanext.datagov_inventory.dcat.validator import (
            process_export_with_error_tracking
        )
    except ImportError:
        log.exception('Failed to import validator module')
        return "Error generating export", 500

    log.debug(f'Generating DCAT-US v3.0 export for org: {org_id}')

    if org_id is None:
        return "Invalid organization id"

    try:
        toolkit.check_access(
            'package_create',
            {'model': model, 'user': g.user},
            {'owner_org': org_id}
        )
    except toolkit.NotAuthorized:
        log.error(
            'NotAuthorized to generate DCAT v3.0 for org %s (user: %s)',
            org_id, g.user
        )
        return "Not Authorized"

    try:
        packages = get_packages(owner_org=org_id, with_private=True)

        json_export_map = get_export_map_json()
        output = []
        Package2Pod.seen_identifiers = set()

        for pkg in packages:
            datajson_entry = Package2Pod.convert_package(
                pkg, json_export_map, redaction_enabled=False
            )
            if datajson_entry:
                output.append(datajson_entry)

        catalog_v1_1 = Package2Pod.wrap_json_catalog(output, json_export_map)

        zip_binary = process_export_with_error_tracking(catalog_v1_1)

        resp = Response(
            zip_binary, mimetype='application/octet-stream'
        )
        resp.headers['Content-Disposition'] = (
            'attachment; filename="dcat-v3.zip"'
        )

        return resp

    except Exception:
        log.exception('Error generating DCAT v3.0 export for org %s', org_id)
        return "Error generating export", 500


pusher.add_url_rule(
    '/organization/<org_id>/dcat-v3.json',
    view_func=generate_dcat_v3
)


def user_org_roles_table_sections(users):
    active_users = [user for user in users if user['state'] == 'active']
    sysadmins = [user for user in active_users if user['sysadmin']]
    users_with_orgs = [
        user for user in active_users
        if not user['sysadmin'] and user['organizations']
    ]
    users_without_orgs = [
        user for user in active_users
        if not user['sysadmin'] and not user['organizations']
    ]

    return [
        _user_org_roles_section('Sysadmins', 'sysadmins', sysadmins,
                                ['user', 'email', 'last_active',
                                 'organization', 'role']),
        _user_org_roles_section('Users with organizations',
                                'users-with-organizations', users_with_orgs,
                                ['user', 'email', 'last_active',
                                 'organization', 'role'],
                                sortable=True),
        _user_org_roles_section('Users without organizations',
                                'users-without-organizations',
                                users_without_orgs,
                                ['user', 'email', 'last_active'],
                                sortable=True),
    ]


def deleted_users_table_section(users):
    deleted_users = [user for user in users if user['state'] == 'deleted']
    return _user_org_roles_section(
        'Deleted Users', 'deleted-users', deleted_users,
        ['user', 'email', 'last_active', 'organization'], sortable=True
    )


def _user_org_roles_section(title, section_id, users, columns, sortable=False):
    rows = [
        _user_org_roles_row_values(user, user['organizations'], columns)
        for user in users
    ]

    return {
        'id': section_id,
        'title': title,
        'columns': columns,
        'count': len(users),
        'labels': _user_org_roles_column_labels(columns),
        'rows': rows,
        'sortable': sortable,
    }


def _user_org_roles_column_labels(columns):
    labels = {
        'user': 'User',
        'email': 'Email',
        'last_active': 'Last Active',
        'sysadmin': 'Sysadmin',
        'organization': 'Organization',
        'role': 'Role',
    }
    return [labels[column] for column in columns]


def _user_org_roles_row_values(user, organizations, columns):
    values = {
        'user': user['name'] or '',
        'email': user['email'] or '',
        'last_active': user['last_active'] or '',
        'sysadmin': 'yes' if user['sysadmin'] else 'no',
        'organization': '',
        'role': '',
    }
    row = []
    for column in columns:
        cell = {
            'value': values[column],
            'url': _user_org_roles_cell_url(column, user),
            'user_id': user['id'] if column == 'user' else None,
            'items': [],
        }

        if column == 'organization':
            cell['items'] = [
                {
                    'value': organization['name'] or '',
                    'url': _organization_manage_members_url(organization),
                }
                for organization in organizations
            ]
        elif column == 'role':
            cell['items'] = [
                {'value': organization['role'] or '', 'url': ''}
                for organization in organizations
            ]

        row.append(cell)

    return row


def _user_org_roles_cell_url(column, user):
    if column == 'user':
        return _user_url(user)
    return ''


def _user_url(user):
    name = user['name'] or ''
    if not name:
        return ''
    return '/user/{}'.format(quote(name))


def _organization_manage_members_url(organization):
    name = organization['name'] or ''
    if not name:
        return ''
    return '/organization/manage_members/{}'.format(quote(name))


@pusher.before_app_request
def check_dataset_access():
    if toolkit.request.path in ('/dataset/', '/dataset'):
        if not current_user.is_authenticated and not g.user:
            return base.render(u'error/anonymous.html'), 403


@pusher.before_app_request
def refresh_session():
    """ Refresh session expiration time on each request """
    session.modified = True
