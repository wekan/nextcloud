<?php

declare(strict_types=1);

namespace OCA\WekanAssistant\Controller;

use OCA\AppAPI\Service\AppAPIService;
use OCA\AppAPI\Service\ExAppService;
use OCP\AppFramework\Http;
use OCP\AppFramework\Http\Attribute\NoCSRFRequired;
use OCP\AppFramework\Http\Attribute\PublicPage;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IRequest;
use OCP\IUserSession;

class BridgeController extends OCSController {
    public function __construct(
        IRequest $request,
        private AppAPIService $appApi,
        private ExAppService $exApps,
        private IUserSession $users,
    ) {
        parent::__construct('wekan_assistant', $request);
    }

    #[PublicPage]
    #[NoCSRFRequired]
    public function request(string $operation, array $payload = []): DataResponse {
        if ($this->request->getHeader('EX-APP-ID') !== 'context_agent'
            || !$this->appApi->validateExAppRequestToNC($this->request)) {
            return new DataResponse(['error' => 'Unauthorized'], Http::STATUS_UNAUTHORIZED);
        }
        $user = $this->users->getUser();
        if ($user === null || !$user->isEnabled()) {
            return new DataResponse(['error' => 'An enabled user is required'], Http::STATUS_FORBIDDEN);
        }
        $wekan = $this->exApps->getExApp('wekan');
        if ($wekan === null || !$wekan->getEnabled()) {
            return new DataResponse(['error' => 'WeKan is not enabled'], Http::STATUS_SERVICE_UNAVAILABLE);
        }
        if ($operation === 'api') {
            $route = '/_assistant/api';
            $method = 'POST';
        } elseif ($operation === 'catalog' && $payload === []) {
            $route = '/api/wekan.yml';
            $method = 'GET';
        } else {
            return new DataResponse(['error' => 'Invalid operation'], Http::STATUS_BAD_REQUEST);
        }
        $response = $this->appApi->requestToExApp(
            $wekan, $route, $user->getUID(), $method, $payload, ['timeout' => 90], $this->request,
        );
        if (is_array($response)) {
            return new DataResponse(['error' => 'WeKan request failed'], Http::STATUS_BAD_GATEWAY);
        }
        return new DataResponse([
            'status_code' => $response->getStatusCode(),
            'body' => $response->getBody(),
        ]);
    }
}
